using System.Net;
using System.Net.Http.Headers;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Portal;
using Biason.Agent.Core.Versoes;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 4: a implantação em dez etapas, com e sem o recurso <c>implantacao</c> do Portal: cada etapa e a retomada
/// (<c>reaproveitada</c>), a configuração (gravada fora da pasta da versão; obrigatório sem valor espera), os testes de
/// prontidão (aprovados, reprovados, sem SDK, sem host, tempo esgotado), o registro das versões disponíveis e a recusa
/// <c>IMPLANTACAO_PENDENTE</c>. O relatório e o andamento são conferidos com os schemas de <c>contracts/</c>. Nada roda de
/// verdade: o Portal é falso, os passos do Python são falsos e o "host de sessão" só escreve o JSON que o SDK escreveria.
/// </summary>
public sealed class ImplantacaoTests : IDisposable
{
    private const string Chave = "integracao-contabil";
    private const string Versao = "1.2.0";
    private const string VersaoDoPython = "3.12.10";
    private const long Revisao = 11;
    private const string ValorDaPasta = @"C:\Contabil\valor-que-nao-vai-ao-registro";

    private static readonly DateTimeOffset Agora = new(2026, 12, 10, 12, 0, 0, TimeSpan.Zero);

    private readonly PastaTemporaria _pasta = new();
    private readonly RelogioDeTeste _relogio = new(Agora);
    private readonly PublicacaoDeTeste _publicacao = new();
    private readonly Registro _registro;
    private readonly PortalFalso _portalFalso = new();
    private readonly PortalHttps _portal;
    private readonly PacotesDeAutomacao _pacotes;
    private readonly AmbientesPython _python;
    private readonly LancadorDeTeste _lancador;
    private readonly PecasDaImplantacao _pecas;
    private readonly List<string> _passosDoPython = [];
    private readonly List<JsonObject> _andamentos = [];
    private readonly List<JsonObject> _relatorios = [];
    private readonly string _dados;

    public ImplantacaoTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", _relogio, noConsole: false, noWindows: false);
        string raiz = Path.Combine(_pasta.Caminho, "raiz.pem");
        File.WriteAllText(raiz, _publicacao.RaizPem);
        _dados = Path.Combine(_pasta.Caminho, "dados");
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = _dados,
            NomeDaMaquina = "TESTE",
            Hostname = "teste",
            ArquivoDaRaiz = raiz,
        };
        _pacotes = new PacotesDeAutomacao(config, _relogio, _registro);
        _python = new AmbientesPython(_pacotes, _registro, RodarPassoAsync);
        using (WindowsIdentity eu = WindowsIdentity.GetCurrent())
        {
            _lancador = new LancadorDeTeste(eu.User!.Value);
        }

        _pecas = new PecasDaImplantacao(
            new ConfiguracoesDasAutomacoes(_dados, _registro),
            new VersoesDisponiveis(Path.Combine(_dados, "estado"), _registro),
            new TestesDeProntidao(_lancador, _dados, _registro, _relogio));

        // O runtime Python assinado (só o python.exe: nada roda de verdade).
        (byte[] envelope, byte[] pacote) = _publicacao.Versao(VersaoDoPython, new Dictionary<string, byte[]>
            {
                ["python.exe"] = [0x4d, 0x5a],
                ["Lib/ensurepip/_bundled/pip-25.0.1-py3-none-any.whl"] = [0x50, 0x4b], // o pip que instala no ambiente (Agent 0.5.0)
            },
            chave: _publicacao.Conteudo, tipo: "runtime", chaveDoManifesto: AmbientesPython.ChaveDoRuntime);
        _portalFalso.Rotas[$"{PortalHttps.Base}/runtimes/python/{VersaoDoPython}/manifesto"] = envelope;
        _portalFalso.Rotas[$"{PortalHttps.Base}/runtimes/python/{VersaoDoPython}/pacote"] = pacote;
        _portalFalso.Rotas[$"{PortalHttps.Base}/confianca/declaracao"] = _publicacao.Declaracao(Agora.AddDays(-1));
        _portal = new PortalHttps(new Uri("https://portal.teste"), _portalFalso);
    }

    public void Dispose()
    {
        PacotesDeAutomacao.ApagarPasta(_pacotes.PastaDasAutomacoes); // os arquivos conferidos ficam só leitura
        PacotesDeAutomacao.ApagarPasta(_pacotes.PastaDosRuntimes);
        _portal.Dispose();
        _portalFalso.Dispose();
        _registro.Dispose();
        _publicacao.Dispose();
        _pasta.Dispose();
    }

    // ------------------------------------------------------------------ com o recurso: as dez etapas

    [Fact]
    public async Task Com_o_recurso_cada_etapa_e_contada_e_a_versao_testada_fica_disponivel()
    {
        byte[] pacote = Publicar(Descricao(CampoObrigatorio()));
        _lancador.Responder = _ => (Sdk(pronto: true, Teste("python", "aprovado"), Teste("dominio_abre", "aprovado", origem: "automacao")), Normal(0));
        PreparoAntecipado preparo = Preparo();

        Assert.True(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta, ["nao_declarado"] = "fora" }), comImplantacao: true));

        // O relatório: as dez etapas, nesta ordem, com o que aconteceu de verdade.
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("disponivel", Texto(relatorio["situacao"]));
        Assert.Equal(Revisao, relatorio["revision"]!.GetValue<long>());
        Assert.Equal(
            [("diagnostico", "pulada"), ("download", "concluida"), ("integridade", "concluida"), ("ambiente", "concluida"),
             ("pre_instalacao", "concluida"), ("dependencias", "concluida"), ("configuracao", "concluida"), ("testes", "concluida"),
             ("registro", "concluida"), ("disponivel", "concluida")],
            Etapas(relatorio));
        JsonObject download = Etapa(relatorio, "download");
        Assert.Equal(pacote.Length, download["bytes"]!.GetValue<long>());
        Assert.Equal(pacote.Length, download["total_bytes"]!.GetValue<long>());
        Assert.Equal(100, download["progresso"]!.GetValue<int>());
        Assert.Equal(1, download["tentativas"]!.GetValue<int>());
        Assert.All(relatorio["etapas"]!.AsArray().Where(e => Texto(e!["etapa"]) != "download"), e => Assert.Null(e!["progresso"])); // só com medição real
        Assert.All(relatorio["etapas"]!.AsArray().Where(e => Texto(e!["situacao"]) == "concluida"), e =>
        {
            Assert.NotNull(e!["inicio"]);
            Assert.NotNull(e["fim"]);
            Assert.NotNull(e["duracao_ms"]);
        });
        JsonObject testes = relatorio["testes"]!.AsObject();
        Assert.True(testes["aplicavel"]!.GetValue<bool>());
        Assert.True(testes["pronto"]!.GetValue<bool>());
        Assert.Equal(["python", "dominio_abre"], testes["itens"]!.AsArray().Select(i => Texto(i!["chave"])));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));

        // O andamento: a etapa em cada item, testando só enquanto os testes rodam, ok no fim.
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));
        var itens = _andamentos.Select(a => a["items"]!.AsArray().OfType<JsonObject>().Single(i => Texto(i["kind"]) == "automation")).ToList();
        Assert.Contains(itens, i => Texto(i["state"]) == "testando" && Texto(i["etapa"]) == "testes");
        Assert.Contains(itens, i => Texto(i["state"]) == "baixando" && Texto(i["etapa"]) == "download");
        Assert.Equal(("ok", "disponivel"), (Texto(itens[^1]["state"]), Texto(itens[^1]["etapa"])));
        Assert.Contains(_andamentos, a => a["items"]!.AsArray().Any(i => Texto(i!["kind"]) == "runtime" && Texto(i["state"]) == "ok"));

        // A configuração: fora da pasta da versão, só os campos declarados, no formato que o SDK lê.
        string arquivo = Path.Combine(_dados, "configuracoes", Chave, "configuracao.json");
        Assert.Equal(new JsonObject { ["pasta_dominio"] = ValorDaPasta }.ToJsonString(), File.ReadAllText(arquivo));
        Assert.Equal(arquivo, ConfiguracoesDasAutomacoes.ArquivoExistente(_dados, Chave));

        // Os testes: no venv da versão, pelo host de sessão, sem janela, com a configuração e um tempo limite.
        PedidoDeLancamento pedido = Assert.Single(_lancador.Pedidos);
        string venv = AmbientesPython.PastaDoAmbiente(_pacotes.PastaDosAmbientes, Chave, Versao);
        Assert.Equal(Path.Combine(venv, "Scripts", "python.exe"), pedido.Executavel);
        Assert.Equal(["-I", "-B", "-X", "utf8", "-c", TestesDeProntidao.Partida], pedido.Argumentos.Take(6));
        Assert.Equal(["prontidao", PastaDoPacote(), "--json", "--configuracao", arquivo, "--evidencias"], pedido.Argumentos.Skip(7).Take(6));
        Assert.StartsWith(Path.Combine(_dados, "execucoes", "prontidao-"), pedido.Argumentos[6], StringComparison.OrdinalIgnoreCase);
        Assert.Equal(arquivo, pedido.Ambiente[ConfiguracoesDasAutomacoes.VariavelDoArquivo]);
        Assert.False(pedido.Janela);
        Assert.True(pedido.CapturarSaida);
        Assert.Matches("^[A-Za-z0-9_.-]{1,128}$", pedido.Id);
        Assert.Equal(DescricaoDaVersao.SegundosDoPadrao + 90 + (int)TestesDeProntidao.Folga.TotalSeconds, pedido.TempoMaximoSegundos);

        // O registro: disponível, com a marca da configuração testada; a oferta passa.
        VersaoRegistrada registrada = _pecas.Versoes.Ler(Chave, Versao)!;
        Assert.Equal(VersaoRegistrada.Disponivel, registrada.Situacao);
        Assert.True(registrada.ComTestes);
        Assert.Equal(ConfiguracoesDasAutomacoes.Marca(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), registrada.Marca);
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta })), comImplantacao: true));

        // No registro do Agent, só as chaves da configuração: nunca o valor.
        string logs = LerLogs();
        Assert.Contains("implantacao.configuracao", logs);
        Assert.DoesNotContain("valor-que-nao-vai-ao-registro", logs);
    }

    [Fact]
    public async Task Retomada_reaproveita_o_que_ainda_vale_e_nao_testa_de_novo()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();
        JsonArray automacoes = Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta });
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true));
        int downloads = _portalFalso.Pedidos.Count(p => p.EndsWith("/pacote", StringComparison.Ordinal));
        int passos = _passosDoPython.Count;

        // Revisão nova (outra automação mudou, por exemplo): tudo de novo, mas o que vale é reaproveitado.
        _relatorios.Clear();
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true, revisao: Revisao + 1));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal(
            [("diagnostico", "pulada"), ("download", "reaproveitada"), ("integridade", "concluida"), ("ambiente", "reaproveitada"),
             ("pre_instalacao", "reaproveitada"), ("dependencias", "reaproveitada"), ("configuracao", "reaproveitada"), ("testes", "reaproveitada"),
             ("registro", "reaproveitada"), ("disponivel", "concluida")],
            Etapas(relatorio));
        Assert.Equal(Revisao + 1, relatorio["revision"]!.GetValue<long>());
        Assert.True(relatorio["testes"]!["pronto"]!.GetValue<bool>()); // o resultado guardado
        Assert.Single(_lancador.Pedidos);
        Assert.Equal(downloads, _portalFalso.Pedidos.Count(p => p.EndsWith("/pacote", StringComparison.Ordinal)));
        Assert.Equal(passos, _passosDoPython.Count);
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    [Fact]
    public async Task Configuracao_que_muda_refaz_configuracao_testes_e_registro_e_ate_la_a_oferta_espera()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();
        Assert.True(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true));

        JsonArray outra = Item(new JsonObject { ["pasta_dominio"] = @"D:\Outra" });
        var recusa = preparo.ConferirExecucao(Oferta(), Desejado(outra), comImplantacao: true);
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, recusa?.Codigo);
        Assert.Contains("configuração mudou", recusa?.Motivo);

        _relatorios.Clear();
        Assert.True(await Convergir(preparo, outra, comImplantacao: true, revisao: Revisao + 1));
        var etapas = Etapas(_relatorios[^1]).ToDictionary(e => e.Etapa, e => e.Situacao);
        Assert.Equal("reaproveitada", etapas["download"]);
        Assert.Equal("reaproveitada", etapas["dependencias"]);
        Assert.Equal("concluida", etapas["configuracao"]);
        Assert.Equal("concluida", etapas["testes"]);
        Assert.Equal("concluida", etapas["registro"]);
        Assert.Equal(2, _lancador.Pedidos.Count);
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(outra), comImplantacao: true));
    }

    [Fact]
    public async Task Maquina_que_nao_atende_para_no_diagnostico_sem_baixar()
    {
        Publicar(Descricao(CampoObrigatorio()));
        JsonObject perfil = RequisitosTests.Perfil(sessao: false);
        PreparoAntecipado preparo = new(_pacotes, _python, _registro, _relogio,
            new Requisitos.ConferenciaDosRequisitos(() => perfil, RequisitosTests.SempreConecta), _pecas);
        JsonArray automacoes = Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta });
        automacoes[0]!["requisitos"] = RequisitosTests.Requisitos("tela");

        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));

        JsonObject item = UltimoItem();
        Assert.Equal(("nao_atende", "diagnostico"), (Texto(item["state"]), Texto(item["etapa"])));
        Assert.Equal("modo tela", Texto(item["motivos"]![0]!["requisito"]));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("nao_atende", Texto(relatorio["situacao"]));
        Assert.Equal("falhou", Texto(Etapa(relatorio, "diagnostico")["situacao"]));
        Assert.Equal("pendente", Texto(Etapa(relatorio, "download")["situacao"]));
        Assert.Empty(_portalFalso.Pedidos); // nem o manifesto
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));

        // Alguém entrou com tela: o diagnóstico passa e a implantação segue.
        perfil = RequisitosTests.Perfil(sessao: true);
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Equal("concluida", Texto(Etapa(_relatorios[^1], "diagnostico")["situacao"]));
        Assert.Equal("disponivel", Texto(_relatorios[^1]["situacao"]));
    }

    [Fact]
    public async Task Pacote_que_nao_confere_falha_na_integridade_e_nao_e_extraido()
    {
        byte[] pacote = Publicar(Descricao(CampoObrigatorio()));
        byte[] estragado = (byte[])pacote.Clone();
        estragado[^10] ^= 0xFF;
        _portalFalso.Rotas[$"{PortalHttps.Base}/preparos/{Chave}/{Versao}/pacote"] = estragado;
        PreparoAntecipado preparo = Preparo();

        Assert.False(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true));

        JsonObject item = UltimoItem();
        Assert.Equal(("falhou", "PACKAGE_PREPARATION_FAILED", "integridade"), (Texto(item["state"]), Texto(item["error_code"]), Texto(item["etapa"])));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("falhou", Texto(relatorio["situacao"]));
        Assert.Equal("concluida", Texto(Etapa(relatorio, "download")["situacao"]));
        Assert.Equal(("falhou", "PACKAGE_PREPARATION_FAILED"), (Texto(Etapa(relatorio, "integridade")["situacao"]), Texto(Etapa(relatorio, "integridade")["error_code"])));
        Assert.Equal("pendente", Texto(Etapa(relatorio, "ambiente")["situacao"]));
        Assert.False(Directory.Exists(PastaDoPacote()));
        Assert.Null(_pecas.Versoes.Ler(Chave, Versao));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    // ------------------------------------------------------------------ configuração

    [Fact]
    public async Task Obrigatorio_sem_valor_nem_padrao_fica_aguardando_configuracao_e_nao_testa()
    {
        Publicar(Descricao(
            CampoObrigatorio(),
            new JsonObject { ["chave"] = "empresa", ["rotulo"] = "Empresa", ["tipo"] = "texto", ["obrigatorio"] = true, ["padrao"] = "1" },
            new JsonObject { ["chave"] = "observacao", ["rotulo"] = "Observação", ["tipo"] = "texto", ["obrigatorio"] = false }));
        PreparoAntecipado preparo = Preparo();

        Assert.False(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = "" }), comImplantacao: true));

        JsonObject item = UltimoItem();
        Assert.Equal(("aguardando_configuracao", "configuracao"), (Texto(item["state"]), Texto(item["etapa"])));
        JsonObject motivo = Assert.Single(item["motivos"]!.AsArray())!.AsObject();
        Assert.Equal("configuracao:pasta_dominio", Texto(motivo["requisito"]));
        Assert.Equal("Pasta da Domínio sem valor", Texto(motivo["detalhe"]));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("aguardando_configuracao", Texto(relatorio["situacao"]));
        Assert.Equal(["pasta_dominio"], relatorio["configuracao_faltando"]!.AsArray().Select(Texto));
        Assert.Equal("aguardando", Texto(Etapa(relatorio, "configuracao")["situacao"]));
        Assert.Equal("pendente", Texto(Etapa(relatorio, "testes")["situacao"]));
        Assert.Empty(_lancador.Pedidos);
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(Oferta(), Desejado(Item(new JsonObject())), comImplantacao: true)?.Codigo);
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));

        // O valor chegou (revisão nova): segue para os testes e fica disponível.
        Assert.True(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true, revisao: Revisao + 1));
        Assert.Equal("disponivel", Texto(_relatorios[^1]["situacao"]));
        Assert.Single(_lancador.Pedidos);
    }

    [Fact]
    public async Task Variaveis_de_ambiente_vem_do_portal_so_para_o_processo_e_segredo_sem_valor_espera()
    {
        const string Senha = "S3nh@-que-nunca-vai-ao-registro";
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();
        JsonObject valores() => new() { ["pasta_dominio"] = ValorDaPasta };
        string marca = new('a', 64);

        // Segredo obrigatório sem valor no Portal: a versão espera a configuração, sem pedir valores nem testar.
        Assert.False(await Convergir(preparo, ComAmbiente(Item(valores()), marca, "dominio"), comImplantacao: true));
        JsonObject item = UltimoItem();
        Assert.Equal(("aguardando_configuracao", "configuracao"), (Texto(item["state"]), Texto(item["etapa"])));
        JsonObject motivo = Assert.Single(item["motivos"]!.AsArray())!.AsObject();
        Assert.Equal("ambiente:dominio", Texto(motivo["requisito"]));
        Assert.Contains("Requisitos da automação", Texto(motivo["detalhe"]));
        Assert.Empty(_lancador.Pedidos);
        Assert.DoesNotContain(_portalFalso.Pedidos, r => r.EndsWith("/ambiente", StringComparison.Ordinal));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));

        // Valor preenchido: o Agent pede ao Portal e os testes recebem nas variáveis do processo (nome reservado fica de fora).
        _portalFalso.Rotas[$"{PortalHttps.Base}/preparos/{Chave}/{Versao}/ambiente"] = Encoding.UTF8.GetBytes(new JsonObject
        {
            ["marca"] = marca,
            ["variaveis"] = new JsonObject { ["AMBIENTE"] = "teste", ["DOMINIO_DB_PASSWORD"] = Senha, ["PATH"] = @"C:\mau", ["PORTAL_MODO"] = "x" },
            ["faltando"] = new JsonArray(),
            ["sensiveis"] = new JsonArray("DOMINIO_DB_PASSWORD"),
        }.ToJsonString());
        JsonObject vazou = Teste("dominio_abre", "aprovado", origem: "automacao");
        vazou["obtido"] = $"entrou com {Senha}";
        _lancador.Responder = _ => (Sdk(pronto: true, vazou), Normal(0));
        Assert.True(await Convergir(preparo, ComAmbiente(Item(valores()), marca), comImplantacao: true, revisao: Revisao + 1));

        PedidoDeLancamento pedido = Assert.Single(_lancador.Pedidos);
        Assert.Equal("teste", pedido.Ambiente["AMBIENTE"]);
        Assert.Equal(Senha, pedido.Ambiente["DOMINIO_DB_PASSWORD"]);
        Assert.False(pedido.Ambiente.ContainsKey("PATH"));
        Assert.False(pedido.Ambiente.ContainsKey("PORTAL_MODO"));
        Assert.DoesNotContain(Senha, string.Join(" ", pedido.Argumentos)); // nunca na linha de comando
        Assert.DoesNotContain(Senha, LerLogs());
        Assert.Contains("implantacao.ambiente", LerLogs());
        Assert.DoesNotContain(Senha, _relatorios[^1].ToJsonString()); // o resultado dos testes passa pela máscara
        Assert.Contains("***", _relatorios[^1].ToJsonString());
        Assert.Equal("disponivel", Texto(_relatorios[^1]["situacao"]));
        Assert.DoesNotContain(Directory.EnumerateFiles(_dados, "*", SearchOption.AllDirectories),
            f => !f.EndsWith(".zip", StringComparison.Ordinal) && File.ReadAllText(f).Contains(Senha, StringComparison.Ordinal)); // nem em disco
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(ComAmbiente(Item(valores()), marca)), comImplantacao: true));

        // Valor trocado no Portal (marca nova): a oferta espera e os testes rodam de novo com o valor novo.
        JsonArray outra = ComAmbiente(Item(valores()), new string('b', 64));
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(Oferta(), Desejado(outra), comImplantacao: true)?.Codigo);
        Assert.True(await Convergir(preparo, outra, comImplantacao: true, revisao: Revisao + 2));
        Assert.Equal(2, _lancador.Pedidos.Count);
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(outra), comImplantacao: true));
    }

    [Fact]
    public async Task Portal_que_nao_entrega_as_variaveis_deixa_os_testes_esperando()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();
        Assert.False(await Convergir(preparo, ComAmbiente(Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), new string('a', 64)),
            comImplantacao: true));
        Assert.Empty(_lancador.Pedidos);
        JsonObject testes = Etapa(_relatorios[^1], "testes");
        Assert.Equal("aguardando", Texto(testes["situacao"]));
        Assert.Contains("HTTP 404", Texto(testes["detalhe"]));
        Assert.Contains("implantacao.ambiente_indisponivel", LerLogs());
    }

    [Fact]
    public async Task Sem_o_recurso_falta_de_configuracao_e_falhou_do_contrato_basico()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();

        Assert.False(await Convergir(preparo, Item(new JsonObject()), comImplantacao: false));

        JsonObject item = UltimoItem();
        Assert.Equal("falhou", Texto(item["state"]));
        Assert.Equal("PACKAGE_PREPARATION_FAILED", Texto(item["error_code"]));
        Assert.Null(item["motivos"]);
        Assert.Null(item["etapa"]);
        Assert.Empty(_relatorios);
        Assert.Equal("PACKAGE_PREPARATION_FAILED", preparo.ConferirExecucao(Oferta(), Desejado(Item(new JsonObject())), comImplantacao: false)?.Codigo);
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));
    }

    // ------------------------------------------------------------------ sem o recurso

    [Fact]
    public async Task Sem_o_recurso_o_andamento_e_o_do_contrato_basico_e_nao_ha_relatorio()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();

        Assert.True(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: false));

        Assert.Empty(_relatorios);
        var itens = _andamentos.SelectMany(a => a["items"]!.AsArray().OfType<JsonObject>()).ToList();
        Assert.All(itens, i => Assert.Null(i["etapa"]));
        Assert.DoesNotContain(itens, i => Texto(i["state"]) is "testando" or "aguardando_configuracao");
        Assert.Equal("ok", Texto(UltimoItem()["state"]));
        Assert.Single(_lancador.Pedidos); // as regras valem igual: a versão com SDK passou nos testes
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));

        // Versão que o estado desejado não trouxe nem foi implantada aqui: sem o recurso, como antes (a tentativa prepara);
        // com ele (Agent 0.5.0), recusada: nada roda sem a implantação ter terminado na máquina.
        JsonObject outra = Oferta();
        outra["automation"]!["version"] = "9.9.9";
        Assert.Null(preparo.ConferirExecucao(outra, Desejado(Item(new JsonObject())), comImplantacao: false));
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(outra, Desejado(Item(new JsonObject())), comImplantacao: true)?.Codigo);

        // O Portal foi atualizado (mesma revisão, agora com o recurso): as etapas e o relatório saem, sem testar de novo.
        Assert.True(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true));
        Assert.Equal("disponivel", Texto(_relatorios[^1]["situacao"]));
        Assert.Equal("reaproveitada", Texto(Etapa(_relatorios[^1], "testes")["situacao"]));
        Assert.Equal("disponivel", Texto(UltimoItem()["etapa"]));
        Assert.Single(_lancador.Pedidos);
    }

    // ------------------------------------------------------------------ testes de prontidão

    [Fact]
    public async Task Testes_reprovados_nao_deixam_a_versao_disponivel_e_so_rodam_de_novo_depois_da_espera()
    {
        Publicar(Descricao(CampoObrigatorio()));
        _lancador.Responder = _ => (Sdk(pronto: false, Teste("python", "aprovado"), Teste("dominio_abre", "reprovado", origem: "automacao"),
            Teste("opcional", "reprovado", obrigatorio: false)), Normal(1));
        PreparoAntecipado preparo = Preparo();
        JsonArray automacoes = Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta });

        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));

        JsonObject item = UltimoItem();
        Assert.Equal(("falhou", "READINESS_FAILED", "testes"), (Texto(item["state"]), Texto(item["error_code"]), Texto(item["etapa"])));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("reprovada", Texto(relatorio["situacao"]));
        JsonObject etapa = Etapa(relatorio, "testes");
        Assert.Equal(("falhou", "READINESS_FAILED"), (Texto(etapa["situacao"]), Texto(etapa["error_code"])));
        Assert.Equal("1 de 2 obrigatórios não aprovados", Texto(etapa["detalhe"]));
        JsonObject reprovado = relatorio["testes"]!["itens"]!.AsArray().Single(i => Texto(i!["chave"]) == "dominio_abre")!.AsObject();
        Assert.Equal(("automacao", "reprovado"), (Texto(reprovado["origem"]), Texto(reprovado["situacao"])));
        Assert.Equal("tela.png", Texto(reprovado["evidencias"]![0]!["arquivo"])); // só o nome do arquivo
        Assert.Null(reprovado["saida"]); // a saída do processo não vai
        Assert.Null(reprovado["conferencias"]);
        Assert.Equal("pendente", Texto(Etapa(relatorio, "registro")["situacao"]));
        Assert.Equal(VersaoRegistrada.Reprovada, _pecas.Versoes.Ler(Chave, Versao)!.Situacao);
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(Oferta(), Desejado(automacoes), comImplantacao: true)?.Codigo);
        Assert.Equal("PACKAGE_PREPARATION_FAILED", preparo.ConferirExecucao(Oferta(), Desejado(automacoes), comImplantacao: false)?.Codigo);
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
        Assert.All(_andamentos, a => ValidadorDeSchema.Conferir("agent.desired_state.status", a));

        // Logo depois: o resultado guardado vale (a máquina não fica só testando).
        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Single(_lancador.Pedidos);
        Assert.Equal("reprovada", Texto(_relatorios[^1]["situacao"]));

        // Passada a espera, roda de novo; agora aprova.
        _relogio.Avancar(PreparoAntecipado.EsperaDepoisDeReprovar + TimeSpan.FromMinutes(1));
        _lancador.Responder = _ => (Sdk(pronto: true, Teste("python", "aprovado")), Normal(0));
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Equal(2, _lancador.Pedidos.Count);
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(automacoes), comImplantacao: true));
    }

    public static TheoryData<string> Reprovacoes => ["nao_verificavel", "codigo_1_sem_reprovado", "ilegivel", "sem_testes", "tempo", "memoria"];

    [Theory]
    [MemberData(nameof(Reprovacoes))]
    public async Task Sem_aprovacao_clara_a_versao_e_reprovada_nunca_aprovada(string caso)
    {
        Publicar(Descricao(CampoObrigatorio()));
        _lancador.Responder = caso switch
        {
            "nao_verificavel" => _ => (Sdk(pronto: true, Teste("python", "aprovado"), Teste("dominio_abre", "nao_verificavel")), Normal(0)),
            "codigo_1_sem_reprovado" => _ => (Sdk(pronto: true, Teste("python", "aprovado")), Normal(1)),
            "ilegivel" => _ => ("Traceback (most recent call last):\n  ...", Normal(0)),
            "sem_testes" => _ => (Sdk(pronto: true), Normal(0)),
            "tempo" => _ => (null, new Termino(null, MotivoDoTermino.Tempo)),
            _ => _ => (null, new Termino(null, MotivoDoTermino.Memoria)),
        };
        PreparoAntecipado preparo = Preparo();

        Assert.False(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true));

        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("reprovada", Texto(relatorio["situacao"]));
        Assert.False(relatorio["testes"]!["pronto"]!.GetValue<bool>());
        Assert.Equal("READINESS_FAILED", Texto(UltimoItem()["error_code"]));
        Assert.Equal(VersaoRegistrada.Reprovada, _pecas.Versoes.Ler(Chave, Versao)!.Situacao);
        if (caso == "tempo")
        {
            Assert.Contains("tempo limite", Texto(Etapa(relatorio, "testes")["detalhe"]));
        }

        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    [Fact]
    public async Task Host_que_recusa_o_lancamento_deixa_a_versao_falhou_sem_testar()
    {
        Publicar(Descricao(CampoObrigatorio()));
        _lancador.Recusar = new FalhaAoLancar("FORA_DAS_PASTAS_PERMITIDAS", "o executável não está nas pastas do Agent");
        PreparoAntecipado preparo = Preparo();

        Assert.False(await Convergir(preparo, Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta }), comImplantacao: true));

        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("falhou", Texto(relatorio["situacao"]));
        Assert.Equal(("falhou", "READINESS_FAILED"), (Texto(Etapa(relatorio, "testes")["situacao"]), Texto(Etapa(relatorio, "testes")["error_code"])));
        Assert.Equal(VersaoRegistrada.NaoTestada, _pecas.Versoes.Ler(Chave, Versao)!.Situacao);
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(Oferta(), null, comImplantacao: true)?.Codigo);
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    [Fact]
    public async Task Sem_host_de_sessao_os_testes_esperam_e_rodam_quando_alguem_entra_no_windows()
    {
        Publicar(Descricao(CampoObrigatorio()));
        _lancador.Conectado = false;
        PreparoAntecipado preparo = Preparo();
        JsonArray automacoes = Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta });

        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));

        JsonObject item = UltimoItem();
        Assert.Equal(("preparando", "testes"), (Texto(item["state"]), Texto(item["etapa"])));
        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("em_andamento", Texto(relatorio["situacao"]));
        Assert.Equal("aguardando", Texto(Etapa(relatorio, "testes")["situacao"]));
        Assert.Contains("entrar no Windows", Texto(Etapa(relatorio, "testes")["detalhe"]));
        Assert.Empty(_lancador.Pedidos);
        Assert.Null(_pecas.Versoes.Ler(Chave, Versao)); // nada registrado: nem disponível, nem reprovada
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, preparo.ConferirExecucao(Oferta(), Desejado(automacoes), comImplantacao: true)?.Codigo);

        // O host de sessão também pode sair no meio do pedido: continua esperando, sem reprovar.
        _lancador.Conectado = true;
        _lancador.Recusar = new FalhaAoLancar("SEM_HOST_DE_SESSAO", "nenhum host conectado");
        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Equal("aguardando", Texto(Etapa(_relatorios[^1], "testes")["situacao"]));
        Assert.Null(_pecas.Versoes.Ler(Chave, Versao));

        _lancador.Recusar = null;
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Equal("disponivel", Texto(_relatorios[^1]["situacao"]));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    [Fact]
    public async Task Maquina_ocupada_os_testes_esperam_e_enquanto_rodam_ofertas_sao_recusadas()
    {
        Publicar(Descricao(CampoObrigatorio()));
        PreparoAntecipado preparo = Preparo();
        bool ocupada = true;
        preparo.MaquinaOcupada = () => ocupada;
        JsonArray automacoes = Item(new JsonObject { ["pasta_dominio"] = ValorDaPasta });

        Assert.False(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.Contains("máquina ficar livre", Texto(Etapa(_relatorios[^1], "testes")["detalhe"]));
        Assert.Empty(_lancador.Pedidos);
        Assert.False(preparo.Testando);

        ocupada = false;
        bool testandoNoLancamento = false;
        _lancador.AoLancar = () => testandoNoLancamento = preparo.Testando;
        Assert.True(await Convergir(preparo, automacoes, comImplantacao: true));
        Assert.True(testandoNoLancamento);
        Assert.False(preparo.Testando);
    }

    [Fact]
    public async Task Versao_sem_o_sdk_fica_disponivel_mas_nunca_conta_como_aprovada()
    {
        Publicar(Descricao(contrato: "1.1", comProntidao: false));
        PreparoAntecipado preparo = Preparo();

        Assert.True(await Convergir(preparo, Item(new JsonObject()), comImplantacao: true));

        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("disponivel", Texto(relatorio["situacao"]));
        Assert.False(relatorio["testes"]!["aplicavel"]!.GetValue<bool>());
        Assert.Null(relatorio["testes"]!["pronto"]);
        Assert.Contains("1.2", Texto(relatorio["testes"]!["motivo"]));
        Assert.Equal("pulada", Texto(Etapa(relatorio, "testes")["situacao"]));
        Assert.Empty(_lancador.Pedidos);
        Assert.False(_pecas.Versoes.Ler(Chave, Versao)!.ComTestes);
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    [Fact]
    public async Task Pacote_sem_a_descricao_grava_os_valores_e_nao_exige_nem_testa()
    {
        var entrada = new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "powershell-script", ["caminho"] = "rodar.ps1" };
        Publicar(null, new Dictionary<string, byte[]> { ["rodar.ps1"] = Encoding.UTF8.GetBytes("Write-Output 'ok'") }, entrada);
        PreparoAntecipado preparo = Preparo();

        Assert.True(await Convergir(preparo, Item(new JsonObject { ["qualquer"] = "valor" }), comImplantacao: true));

        JsonObject relatorio = _relatorios[^1];
        Assert.Equal("disponivel", Texto(relatorio["situacao"]));
        Assert.Contains("antes da descrição", Texto(relatorio["testes"]!["motivo"]));
        Assert.Equal("pulada", Texto(Etapa(relatorio, "pre_instalacao")["situacao"]));
        Assert.Equal("pulada", Texto(Etapa(relatorio, "dependencias")["situacao"]));
        Assert.Equal(new JsonObject { ["qualquer"] = "valor" }.ToJsonString(),
            File.ReadAllText(ConfiguracoesDasAutomacoes.ArquivoExistente(_dados, Chave)!));
        Assert.Empty(_lancador.Pedidos);
        Assert.Null(preparo.ConferirExecucao(Oferta(), Desejado(Item(new JsonObject())), comImplantacao: true));
        Assert.All(_relatorios, r => ValidadorDeSchema.Conferir("agent.implantacao.relatorio", r));
    }

    // ------------------------------------------------------------------ recusa da oferta e recursos

    [Fact]
    public void Oferta_de_versao_pendente_e_recusada_e_testes_rodando_ocupam_a_maquina()
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = Path.Combine(_pasta.Caminho, "gerente"),
            NomeDaMaquina = "MAQ-TESTE",
            Hostname = "maq-teste",
        };
        bool testando = false;
        var gerente = new GerenteDeExecucoes(_lancador, new PacotesDeAutomacao(config, _relogio, _registro), config, _registro, _relogio, () => false)
        {
            ConferirVersao = _ => (PreparoAntecipado.ImplantacaoPendente, "a implantação desta versão ainda não terminou nesta máquina"),
            Testando = () => testando,
        };
        JsonObject oferta = Oferta();
        oferta["execution_mode"] = "background";
        oferta["required_capabilities"] = new JsonArray();

        (string tipo, JsonObject payload) = gerente.Ofertar(oferta)!.Value;
        Assert.Equal("execution.rejected", tipo);
        Assert.Equal(PreparoAntecipado.ImplantacaoPendente, Texto(payload["rejection_code"]));
        ValidadorDeSchema.Conferir("execution.rejected", payload);

        gerente.ConferirVersao = null;
        testando = true;
        (tipo, payload) = gerente.Ofertar(oferta)!.Value;
        Assert.Equal("AGENT_OVERLOADED", Texto(payload["rejection_code"]));
    }

    [Fact]
    public void Recursos_valem_do_ultimo_estado_desejado_e_a_mesma_revisao_com_recursos_novos_acorda()
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = _dados,
            NomeDaMaquina = "TESTE",
            Hostname = "teste",
        };
        Directory.CreateDirectory(config.PastaDoEstado);
        var atualizador = new Atualizador(config, _registro, _relogio, "0.4.0");
        int pedidos = 0;
        atualizador.RevisaoNova = () => pedidos++;
        Assert.False(atualizador.Recursos.ComInventario); // Portal antigo: sem inventário
        Assert.False(atualizador.Recursos.ComImplantacao);

        Assert.True(atualizador.Receber(EstadoDesejado(3, "inventario")));
        Assert.True(atualizador.Recursos.ComInventario);
        Assert.False(atualizador.Recursos.ComImplantacao);
        Assert.Equal(1, pedidos);

        // O Portal atualizado manda a mesma revisão, agora com a implantação: guarda de novo e acorda.
        Assert.True(atualizador.Receber(EstadoDesejado(3, "inventario", "implantacao")));
        Assert.True(atualizador.Recursos.ComImplantacao);
        Assert.Equal(2, atualizador.Desejado()!["recursos"]!.AsArray().Count);
        Assert.Equal(2, pedidos);
        Assert.False(atualizador.Receber(EstadoDesejado(3, "inventario", "implantacao")));
        Assert.Equal(2, pedidos);

        // Guardado para a próxima partida.
        Assert.True(new RecursosDoPortal(config.PastaDoEstado).ComImplantacao);

        // Voltou para um Portal antigo (sem o campo): vale o último recebido, mesmo de revisão menor.
        Assert.False(atualizador.Receber(EstadoDesejado(2)));
        Assert.False(atualizador.Recursos.ComInventario);
        Assert.Equal(3, pedidos);
    }

    // ------------------------------------------------------------------ o relatório

    [Fact]
    public void Relatorio_grande_perde_detalhes_dos_testes_mas_cabe_e_segue_o_contrato()
    {
        var relatorio = new RelatorioDaImplantacao(Chave, Versao, Revisao, _relogio);
        foreach (string etapa in Implantacao.Etapas.Todas)
        {
            relatorio.Iniciar(etapa);
            relatorio.Concluir(etapa, new string('x', 900)); // o detalhe passa de 500: é cortado
        }

        var itens = new JsonArray();
        for (int i = 0; i < 80; i++)
        {
            JsonObject teste = Teste($"teste_{i}", i % 3 == 0 ? "reprovado" : "aprovado");
            teste["mensagens"] = new JsonArray(Enumerable.Range(0, 30).Select(_ => (JsonNode?)new string('m', 700)).ToArray());
            teste["erro"] = new string('e', 3000);
            itens.Add(teste);
        }

        relatorio.Testes = TestesDeProntidao.Mapear(new JsonObject { ["pronto"] = false, ["resumo"] = new string('r', 900), ["testes"] = itens }, 10).Testes;
        relatorio.Terminar(RelatorioDaImplantacao.Reprovada);

        JsonObject inteiro = relatorio.ParaOPortal(10_000_000);
        Assert.Equal(60, inteiro["testes"]!["itens"]!.AsArray().Count); // o contrato aceita até 60
        ValidadorDeSchema.Conferir("agent.implantacao.relatorio", inteiro);

        JsonObject cortado = relatorio.ParaOPortal(20_000);
        Assert.True(Encoding.UTF8.GetByteCount(cortado.ToJsonString()) <= 20_000);
        Assert.Equal(10, cortado["etapas"]!.AsArray().Count);
        Assert.Contains(cortado["testes"]!["itens"]!.AsArray(), i => Texto(i!["situacao"]) == "reprovado"); // os aprovados saem primeiro
        ValidadorDeSchema.Conferir("agent.implantacao.relatorio", cortado);
    }

    [Fact]
    public void Validador_segue_os_exemplos_do_contrato()
    {
        JsonObject tipos = Contratos.Ler("messages", "message-types.json").AsObject();
        foreach ((string nome, JsonObject mensagem) in Contratos.Exemplos("valid", "agent-to-portal"))
        {
            Assert.True(ValidadorDeSchema.Erros(mensagem, "protocol", "v1", "envelope.schema.json").Count == 0, nome);
            string tipo = mensagem["message_type"]!.GetValue<string>();
            Assert.True(tipos.ContainsKey(tipo), nome);
            Assert.True(ValidadorDeSchema.ErrosDoPayload(tipo, mensagem["payload"]).Count == 0, $"{nome}: {string.Join("; ", ValidadorDeSchema.ErrosDoPayload(tipo, mensagem["payload"]))}");
        }

        foreach (string nome in new[] { "agent.implantacao.relatorio--etapa-invalida.json", "agent.desired_state.status--falhou-sem-codigo.json" })
        {
            JsonObject mensagem = Contratos.Exemplos("invalid", "agent-to-portal").Single(e => e.Nome == nome).Mensagem;
            Assert.NotEmpty(ValidadorDeSchema.ErrosDoPayload(mensagem["message_type"]!.GetValue<string>(), mensagem["payload"]));
        }
    }

    // ------------------------------------------------------------------ apoio

    private string PastaDoPacote() => Path.Combine(_pacotes.PastaDasAutomacoes, Chave, Versao, PacotesDeAutomacao.PastaDoPacote);

    private PreparoAntecipado Preparo() => new(_pacotes, _python, _registro, _relogio, null, _pecas);

    private Task<bool> Convergir(PreparoAntecipado preparo, JsonArray automacoes, bool comImplantacao, long revisao = Revisao) =>
        preparo.ConvergirAsync(revisao, automacoes, new JsonArray(new JsonObject { ["key"] = "python", ["version"] = VersaoDoPython }), _portal,
            () => "ast_teste", () => true, () => _andamentos.Add(Andamento(preparo, revisao)), CancellationToken.None, comImplantacao,
            relatorio => _relatorios.Add((JsonObject)relatorio.DeepClone()));

    /// <summary>O andamento como o atualizador manda (o item do Agent e os do preparo).</summary>
    private JsonObject Andamento(PreparoAntecipado preparo, long revisao)
    {
        var itens = new JsonArray(new JsonObject
        {
            ["kind"] = "agent",
            ["key"] = Atualizador.ChaveDoAgent,
            ["version"] = "0.4.0",
            ["state"] = "ok",
            ["since"] = Tempo.Formatar(Agora),
        });
        foreach (JsonObject item in preparo.Itens(revisao))
        {
            itens.Add(item.DeepClone());
        }

        return new JsonObject
        {
            ["revision_applied"] = 0,
            ["revision_target"] = revisao,
            ["observed_at"] = Tempo.Formatar(_relogio.GetUtcNow()),
            ["items"] = itens,
        };
    }

    private JsonObject UltimoItem() =>
        _andamentos[^1]["items"]!.AsArray().OfType<JsonObject>().Single(i => Texto(i["kind"]) == "automation");

    /// <summary>Publica a versão (Python com o SDK, por padrão) no Portal falso; devolve o pacote.</summary>
    private byte[] Publicar(JsonObject? descricao, Dictionary<string, byte[]>? arquivos = null, JsonObject? entrada = null)
    {
        arquivos ??= new Dictionary<string, byte[]>(StringComparer.Ordinal)
        {
            [".python-version"] = Encoding.UTF8.GetBytes($"{VersaoDoPython}\n"),
            ["automation.yaml"] = Encoding.UTF8.GetBytes($"schema_version: \"1.2\"\nautomation:\n  id: {Chave}\n  version: {Versao}\n"),
            ["integracao/__init__.py"] = Encoding.UTF8.GetBytes("def principal():\n    pass\n"),
        };
        if (descricao is not null)
        {
            arquivos[DescricaoDaVersao.Caminho] = Encoding.UTF8.GetBytes(descricao.ToJsonString());
        }

        entrada ??= new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "python-module", ["modulo"] = "integracao" };
        (byte[] envelope, byte[] pacote) = _publicacao.Automacao(Chave, Versao, arquivos, entrada);
        _portalFalso.Rotas[$"{PortalHttps.Base}/preparos/{Chave}/{Versao}/manifesto"] = envelope;
        _portalFalso.Rotas[$"{PortalHttps.Base}/preparos/{Chave}/{Versao}/pacote"] = pacote;
        return pacote;
    }

    private static JsonObject Descricao(params JsonObject[] campos) => Descricao("1.2", true, campos);

    private static JsonObject Descricao(string contrato, bool comProntidao, params JsonObject[] campos)
    {
        var descricao = new JsonObject
        {
            ["schema_version"] = contrato,
            ["automation"] = new JsonObject { ["id"] = Chave, ["version"] = Versao },
            ["configuracao"] = new JsonArray(campos.Select(c => (JsonNode?)c.DeepClone()).ToArray()),
        };
        if (comProntidao)
        {
            descricao["testes"] = new JsonObject
            {
                ["prontidao"] = new JsonArray(new JsonObject { ["chave"] = "dominio_abre", ["funcao"] = "testes.dominio_abre", ["tempo_limite_s"] = 90 }),
            };
        }

        return descricao;
    }

    private static JsonObject CampoObrigatorio() =>
        new() { ["chave"] = "pasta_dominio", ["rotulo"] = "Pasta da Domínio", ["tipo"] = "pasta", ["obrigatorio"] = true };

    private static JsonArray Item(JsonObject valores) =>
        new(new JsonObject { ["kind"] = "A", ["key"] = Chave, ["version"] = Versao, ["configuracao"] = new JsonObject { ["valores"] = valores } });

    /// <summary>O item com o <c>ambiente</c> do estado desejado (Agent 0.5.0): nomes, de onde vem cada valor, a marca e o que falta.</summary>
    private static JsonArray ComAmbiente(JsonArray automacoes, string marca, params string[] faltando)
    {
        automacoes[0]!["ambiente"] = new JsonObject
        {
            ["marca"] = marca,
            ["variaveis"] = new JsonArray(
                new JsonObject { ["nome"] = "AMBIENTE", ["segredo"] = "ambiente.x", ["campo"] = "ambiente", ["obrigatorio"] = true },
                new JsonObject { ["nome"] = "DOMINIO_DB_PASSWORD", ["segredo"] = "dominio", ["campo"] = "senha", ["obrigatorio"] = true }),
            ["faltando"] = new JsonArray(faltando.Select(f => (JsonNode?)f).ToArray()),
        };
        return automacoes;
    }

    private static JsonObject Desejado(JsonArray automacoes) => new() { ["revision"] = Revisao, ["automations"] = automacoes.DeepClone() };

    private static JsonObject EstadoDesejado(long revisao, params string[] recursos)
    {
        var desejado = new JsonObject
        {
            ["revision"] = revisao,
            ["agent"] = new JsonObject { ["version"] = "0.4.0", ["minimum_version"] = "0.1.0" },
        };
        if (recursos.Length > 0)
        {
            desejado["recursos"] = new JsonArray(recursos.Select(r => (JsonNode?)r).ToArray());
        }

        return desejado;
    }

    private static JsonObject Oferta()
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem["payload"]!.DeepClone().AsObject();
        oferta["automation"]!["key"] = Chave;
        oferta["automation"]!["version"] = Versao;
        return oferta;
    }

    /// <summary>O que <c>python -m portal_automacoes prontidao --json</c> escreve (<c>prontidao.py</c>, <c>rodar()</c>).</summary>
    private static string Sdk(bool pronto, params JsonObject[] testes) => new JsonObject
    {
        ["automacao"] = new JsonObject { ["id"] = Chave, ["version"] = Versao },
        ["sdk"] = "0.12.0",
        ["python"] = VersaoDoPython,
        ["pronto"] = pronto,
        ["resumo"] = pronto ? "pronta para rodar" : "não está pronta",
        ["iniciado_em"] = "2026-12-10T12:00:00+00:00",
        ["duracao_ms"] = 4321,
        ["evidencias"] = @"C:\ProgramData\Portal Biason\execucoes\prontidao-x\evidencias",
        ["testes"] = new JsonArray(testes.Select(t => (JsonNode?)t.DeepClone()).ToArray()),
    }.ToJsonString(new JsonSerializerOptions { WriteIndented = true });

    private static JsonObject Teste(string chave, string situacao, bool obrigatorio = true, string origem = "padrao")
    {
        var teste = new JsonObject
        {
            ["chave"] = chave,
            ["nome"] = $"Teste {chave}",
            ["origem"] = origem,
            ["obrigatorio"] = obrigatorio,
            ["situacao"] = situacao,
            ["duracao_ms"] = 150,
            ["descricao"] = "confere o que a automação precisa",
            ["esperado"] = "a Domínio abre",
            ["obtido"] = situacao == "aprovado" ? "abriu" : "não abriu",
            ["conferencias"] = new JsonArray(new JsonObject { ["esperado"] = "x", ["obtido"] = "y", ["ok"] = false }),
            ["mensagens"] = new JsonArray("abrindo", "esperando a janela"),
            ["evidencias"] = new JsonArray(new JsonObject
            {
                ["rotulo"] = "tela",
                ["arquivo"] = $@"C:\ProgramData\Portal Biason\execucoes\prontidao-x\evidencias\{chave}\tela.png",
                ["tamanho"] = 1234,
            }),
            ["saida"] = "o que o processo imprimiu",
        };
        if (situacao != "aprovado")
        {
            teste["erro"] = "a janela não apareceu em 30 s";
        }

        return teste;
    }

    private static Termino Normal(int codigo) => new(codigo, MotivoDoTermino.Normal);

    private static IEnumerable<(string Etapa, string Situacao)> Etapas(JsonObject relatorio) =>
        relatorio["etapas"]!.AsArray().Select(e => (Texto(e!["etapa"]), Texto(e["situacao"]))).ToList();

    private static JsonObject Etapa(JsonObject relatorio, string etapa) =>
        relatorio["etapas"]!.AsArray().Single(e => Texto(e!["etapa"]) == etapa)!.AsObject();

    private static string Texto(JsonNode? no) => no?.GetValue<string>() ?? "";

    private string LerLogs()
    {
        var texto = new StringBuilder();
        foreach (string arquivo in Directory.GetFiles(Path.Combine(_pasta.Caminho, "logs"), "*", SearchOption.AllDirectories))
        {
            using var leitor = new StreamReader(new FileStream(arquivo, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete));
            texto.Append(leitor.ReadToEnd());
        }

        return texto.ToString();
    }

    /// <summary>Os passos do Python, falsos: o venv vira uma pasta com um <c>python.exe</c> vazio (nada roda).</summary>
    private Task<string> RodarPassoAsync(string executavel, IReadOnlyList<string> argumentos, string passo, CancellationToken cancelamento)
    {
        _passosDoPython.Add(passo);
        if (passo.StartsWith("criar o ambiente", StringComparison.Ordinal))
        {
            string venv = argumentos[^1];
            Directory.CreateDirectory(Path.Combine(venv, "Scripts"));
            File.WriteAllBytes(Path.Combine(venv, "Scripts", "python.exe"), []);
            Directory.CreateDirectory(Path.Combine(venv, "Lib", "site-packages"));
            File.WriteAllText(Path.Combine(venv, "pyvenv.cfg"), $"home = {Path.GetDirectoryName(executavel)}\n");
        }

        // A busca do módulo da entrada responde como o script de verdade: achou, com o sys.path usado.
        return Task.FromResult(passo.StartsWith("achar o módulo", StringComparison.Ordinal)
            ? "BIASON-MODULO {\"achou\": true, \"modulo\": \"x\", \"sys_path\": []}\n"
            : "");
    }

    /// <summary>
    /// O host de sessão falso: guarda o pedido e escreve no <c>resultado.json</c> o que o SDK escreveria. Nunca lança
    /// processo nenhum (nem o Python, nem o que veio no pacote).
    /// </summary>
    private sealed class LancadorDeTeste(string sid) : ILancador
    {
        public bool Conectado { get; set; } = true;

        public ContaDeExecucao? Conta => Conectado ? new ContaDeExecucao(sid, Interativa: true) : null;

        public List<PedidoDeLancamento> Pedidos { get; } = [];

        public Func<PedidoDeLancamento, (string? Saida, Termino Termino)> Responder { get; set; } =
            _ => (Sdk(pronto: true, Teste("python", "aprovado"), Teste("dominio_abre", "aprovado", origem: "automacao")), Normal(0));

        public FalhaAoLancar? Recusar { get; set; }

        public Action? AoLancar { get; set; }

        public Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento)
        {
            if (Recusar is { } recusa)
            {
                throw recusa;
            }

            Pedidos.Add(pedido);
            AoLancar?.Invoke();
            (string? saida, Termino termino) = Responder(pedido);
            if (saida is not null)
            {
                File.WriteAllText(pedido.Argumentos[6], saida);
            }

            aoSair(new LinhaDeSaida(Erro: true, "um aviso qualquer no erro padrão"));
            return Task.FromResult<IProcessoLancado>(new Processo(termino));
        }
    }

    private sealed class Processo(Termino termino) : IProcessoLancado
    {
        public int Pid => 4242;

        public Task<Termino> Terminou { get; } = Task.FromResult(termino);

        public Task PararAsync() => Task.CompletedTask;
    }

    /// <summary>O Portal sem rede: as rotas dão os bytes (o pacote responde ao Range com 206).</summary>
    private sealed class PortalFalso : HttpMessageHandler
    {
        public Dictionary<string, byte[]> Rotas { get; } = new(StringComparer.Ordinal);

        public List<string> Pedidos { get; } = [];

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage pedido, CancellationToken cancelamento)
        {
            string rota = pedido.RequestUri!.AbsolutePath;
            lock (Pedidos)
            {
                Pedidos.Add(rota);
            }

            if (!Rotas.TryGetValue(rota, out byte[]? corpo))
            {
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.NotFound) { Content = new ByteArrayContent([]) });
            }

            long inicio = pedido.Headers.Range?.Ranges.Single().From ?? 0;
            if (!rota.EndsWith("/pacote", StringComparison.Ordinal) || inicio == 0)
            {
                var resposta = new ByteArrayContent(corpo);
                if (rota.EndsWith("/ambiente", StringComparison.Ordinal))
                {
                    resposta.Headers.ContentType = new MediaTypeHeaderValue("application/json");
                }

                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.OK) { Content = resposta });
            }

            if (inicio >= corpo.Length)
            {
                return Task.FromResult(new HttpResponseMessage(HttpStatusCode.RequestedRangeNotSatisfiable) { Content = new ByteArrayContent([]) });
            }

            var conteudo = new ByteArrayContent(corpo[(int)inicio..]);
            conteudo.Headers.ContentRange = new ContentRangeHeaderValue(inicio, corpo.Length - 1, corpo.Length);
            return Task.FromResult(new HttpResponseMessage(HttpStatusCode.PartialContent) { Content = conteudo });
        }
    }
}
