using System.Security.Cryptography;
using System.Security.Principal;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Dados;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Agent 0.5.0 (<c>contracts/dados/v1</c>, ADR-071 e ADR-072): o pedido dos dados (contrato, um fim por passo), o bloqueio
/// que recusa as ofertas e sobrevive à partida, a principal fora, o passo que ficou no meio, as rotinas do SDK por um
/// lançador de teste e uma cópia entre dois Agents pela volta da máquina.
/// </summary>
public sealed class DadosTests : IDisposable
{
    private const string Chave = "portal-nfse.baixar-notas";
    private const string Versao = "1.4.0";
    private const string Identidade = "6f1c2a3b-4d5e-4f60-8a7b-9c0d1e2f3a4b";

    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;
    private readonly string _eu;

    public DadosTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
        using WindowsIdentity identidade = WindowsIdentity.GetCurrent();
        _eu = identidade.User!.Value;
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }

    // ------------------------------------------------------------------ o pedido

    [Fact]
    public async Task Pedido_fora_do_contrato_e_recusado_e_o_mesmo_passo_recebe_o_mesmo_fim()
    {
        Agent a = NovoAgent("a");
        Assert.False(a.Dados.Receber(new JsonObject { ["acao"] = "validar" })); // sem passo: o ack recusa

        JsonObject semOrigem = Pedido("restaurar", "pas_1");
        Assert.True(a.Dados.Receber(semOrigem));
        await a.Dados.Andamentos();
        JsonObject fim = Assert.Single(a.Andamentos);
        Assert.Equal("recusado", Texto(fim, "estado"));
        Assert.Equal(CodigosDosDados.PedidoInvalido, Texto(fim, "codigo"));
        Assert.Equal("fim", Texto(fim, "etapa"));

        JsonObject campoInventado = Pedido("validar", "pas_2");
        campoInventado["inventado"] = true;
        Assert.True(a.Dados.Receber(campoInventado));
        Assert.Equal(CodigosDosDados.PedidoInvalido, Texto(a.Andamentos[^1], "codigo"));

        // O mesmo passo de novo: o mesmo fim, sem rodar nada.
        Assert.True(a.Dados.Receber(semOrigem));
        await a.Dados.Andamentos();
        Assert.Equal(fim.ToJsonString(), a.Andamentos[^1].ToJsonString());
        Assert.Empty(a.Lancador.Pedidos);
    }

    [Fact]
    public async Task Validar_roda_a_rotina_do_sdk_uma_vez_por_passo()
    {
        Agent a = NovoAgent("a");
        a.Lancador.Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 3, ["dados_presentes"] = true };
        JsonObject pedido = Pedido("validar", "pas_1");
        ValidadorDeSchema.Conferir("agent.dados.pedido", pedido);
        Assert.True(a.Dados.Receber(pedido));
        await a.Dados.Andamentos();

        Assert.Equal(["preparando", "validando", "fim"], a.Andamentos.Select(x => Texto(x, "etapa")));
        JsonObject fim = a.Andamentos[^1];
        Assert.Equal("concluido", Texto(fim, "estado"));
        Assert.Equal(Identidade, Texto(fim["resultado"], "identidade"));
        Assert.True(fim["resultado"]!["dados_presentes"]!.GetValue<bool>());

        PedidoDeLancamento lancado = Assert.Single(a.Lancador.Pedidos);
        Assert.Equal(["manutencao", "validar", a.Pacote, "--json", "--identidade", Identidade], lancado.Argumentos.Skip(7));
        Assert.Equal(Path.Combine(a.Pasta, "dados-das-automacoes", Chave), lancado.Ambiente["PORTAL_PASTA_DE_DADOS"]);
        Assert.Equal(Identidade, lancado.Ambiente["PORTAL_CONJUNTO_DE_DADOS"]);
        Assert.Equal("3", lancado.Ambiente["PORTAL_ESTRUTURA_DOS_DADOS"]);
        Assert.False(lancado.Janela);

        Assert.True(a.Dados.Receber(pedido));
        await a.Dados.Andamentos();
        Assert.Single(a.Lancador.Pedidos);
        Assert.Equal(fim.ToJsonString(), a.Andamentos[^1].ToJsonString());
    }

    [Fact]
    public async Task Identidade_diferente_falha_e_a_oferta_fica_indisponivel()
    {
        Agent a = NovoAgent("a");
        a.Lancador.Dados = new JsonObject { ["identidade"] = "00000000-0000-4000-8000-000000000000", ["estrutura"] = 3, ["dados_presentes"] = true };
        Assert.True(a.Dados.Receber(Pedido("validar", "pas_1")));
        await a.Dados.Andamentos();

        JsonObject fim = a.Andamentos[^1];
        Assert.Equal("falhou", Texto(fim, "estado"));
        Assert.Equal(CodigosDosDados.IdentidadeDiferente, Texto(fim, "codigo"));
        Assert.Equal(CodigosDosDados.OfertaIndisponivel, a.Dados.ConferirOferta(Oferta(), Desejado())?.Codigo);

        // Estrutura mais antiga que a da versão: falta migrar.
        a.Lancador.Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 2, ["dados_presentes"] = true };
        Assert.True(a.Dados.Receber(Pedido("validar", "pas_2")));
        await a.Dados.Andamentos();
        Assert.Equal(CodigosDosDados.MigracaoPendente, Texto(a.Andamentos[^1], "codigo"));

        a.Lancador.Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 3, ["dados_presentes"] = true };
        Assert.True(a.Dados.Receber(Pedido("validar", "pas_3")));
        await a.Dados.Andamentos();
        Assert.Equal("concluido", Texto(a.Andamentos[^1], "estado"));
        Assert.Null(a.Dados.ConferirOferta(Oferta(), Desejado()));
    }

    [Fact]
    public async Task Rotina_que_a_versao_nao_declara_e_recusada_sem_rodar()
    {
        Agent a = NovoAgent("a", rotinas: ["validar"]);
        Assert.True(a.Dados.Receber(Pedido("backup", "pas_1")));
        await a.Dados.Andamentos();
        Assert.Equal("recusado", Texto(a.Andamentos[^1], "estado"));
        Assert.Equal(CodigosDosDados.RotinaAusente, Texto(a.Andamentos[^1], "codigo"));
        Assert.Empty(a.Lancador.Pedidos);
    }

    [Fact]
    public async Task Restaurar_sobre_dados_que_existem_sem_substituir_e_recusado()
    {
        Agent a = NovoAgent("a");
        a.Lancador.Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 3, ["dados_presentes"] = true };
        // Um backup desta máquina primeiro.
        Assert.True(a.Dados.Receber(Pedido("backup", "pas_1")));
        await a.Dados.Andamentos();
        JsonObject backup = a.Andamentos[^1];
        Assert.Equal("concluido", Texto(backup, "estado"));
        string id = Texto(backup["resultado"]!["arquivo"], "id")!;
        Assert.True(File.Exists(Path.Combine(a.Dados.PastaDosBackups(Chave), id + ".backup")));

        Assert.True(a.Dados.Receber(Pedido("restaurar", "pas_2", new JsonObject { ["origem"] = new JsonObject { ["tipo"] = "backup", ["id"] = id } })));
        await a.Dados.Andamentos();
        Assert.Equal("recusado", Texto(a.Andamentos[^1], "estado"));
        Assert.Equal(CodigosDosDados.JaExistem, Texto(a.Andamentos[^1], "codigo"));
        Assert.DoesNotContain(a.Lancador.Pedidos, p => p.Argumentos[8] == "restaurar");
    }

    // ------------------------------------------------------------------ bloqueio e ofertas

    [Fact]
    public async Task Bloqueio_recusa_as_ofertas_e_sobrevive_a_partida()
    {
        Agent a = NovoAgent("a");
        Assert.True(a.Dados.Receber(Pedido("bloquear", "pas_1", new JsonObject { ["motivo"] = "transferencia" })));
        await a.Dados.Andamentos();
        Assert.Equal(["preparando", "bloqueando", "fim"], a.Andamentos.Select(x => Texto(x, "etapa")));
        Assert.Equal("transferencia", Texto(a.Andamentos[^1]["resultado"], "bloqueio"));

        GerenteDeExecucoes gerente = Gerente(a);
        (string tipo, JsonObject recusa) = gerente.Ofertar(Oferta())!.Value;
        Assert.Equal("execution.rejected", tipo);
        Assert.Equal(CodigosDosDados.OfertaBloqueada, Texto(recusa, "rejection_code"));
        ValidadorDeSchema.Conferir("execution.rejected", recusa);

        // O núcleo reinicia: o bloqueio continua (registro em disco).
        var depois = new RegistroDosDados(Path.Combine(a.Pasta, "estado"), _registro, TimeProvider.System);
        Assert.Equal("transferencia", depois.Bloqueio(Chave)?.Motivo);
        Agent b = NovoAgent("a");
        Assert.Equal(CodigosDosDados.OfertaBloqueada, b.Dados.ConferirOferta(Oferta(), null)?.Codigo);

        Assert.True(b.Dados.Receber(Pedido("desbloquear", "pas_2")));
        await b.Dados.Andamentos();
        Assert.Equal("concluido", Texto(b.Andamentos[^1], "estado"));
        Assert.Null(b.Dados.ConferirOferta(Oferta(), null));
        Assert.Equal("execution.accepted", Gerente(b).Ofertar(Oferta())!.Value.Tipo);
    }

    [Fact]
    public async Task Bloquear_com_execucao_rodando_e_sem_espera_e_recusado_e_desfeito()
    {
        Agent a = NovoAgent("a");
        bool rodando = true;
        a.Dados.Executando = _ => rodando;
        Assert.True(a.Dados.Receber(Pedido("bloquear", "pas_1")));
        await a.Dados.Andamentos();
        Assert.Equal("recusado", Texto(a.Andamentos[^1], "estado"));
        Assert.Equal(CodigosDosDados.ExecucaoEmAndamento, Texto(a.Andamentos[^1], "codigo"));
        Assert.Null(a.Dados.Local.Bloqueio(Chave));

        // Com espera: aguarda a execução acabar e bloqueia.
        Assert.True(a.Dados.Receber(Pedido("bloquear", "pas_2", new JsonObject { ["aguardar_execucoes_s"] = 30 })));
        await Task.Delay(300);
        rodando = false;
        await a.Dados.Andamentos();
        Assert.Contains(a.Andamentos, x => Texto(x, "passo") == "pas_2" && Texto(x, "etapa") == "aguardando_execucoes");
        Assert.Equal("concluido", Texto(a.Andamentos[^1], "estado"));
        Assert.Equal("manutencao", a.Dados.Local.Bloqueio(Chave)?.Motivo);
    }

    [Fact]
    public void Principal_fora_do_ar_recusa_a_oferta_com_dados_indisponiveis()
    {
        Agent a = NovoAgent("a");
        Assert.Equal(CodigosDosDados.OfertaIndisponivel, a.Dados.ConferirOferta(Oferta(), Desejado(principalDisponivel: false))?.Codigo);
        Assert.Equal(CodigosDosDados.OfertaIndisponivel,
            Codigo(Gerente(a, () => Desejado(principalDisponivel: false)).Ofertar(Oferta())));
        Assert.Null(a.Dados.ConferirOferta(Oferta(), Desejado(principalDisponivel: true)));
        Assert.Null(a.Dados.ConferirOferta(Oferta(), Desejado(papel: "principal", principalDisponivel: false)));
    }

    [Fact]
    public void Bloqueio_do_estado_desejado_vale_ate_o_portal_tirar()
    {
        Agent a = NovoAgent("a");
        int mudou = 0;
        a.Dados.Mudou = () => mudou++;
        a.Dados.AplicarEstadoDesejado(Desejado(bloqueio: "migracao"));
        Assert.Equal("migracao", a.Dados.Local.Bloqueio(Chave)?.Motivo);
        Assert.Equal("estado_desejado", a.Dados.Local.Bloqueio(Chave)?.Origem);
        Assert.Equal(CodigosDosDados.OfertaBloqueada, a.Dados.ConferirOferta(Oferta(), Desejado(bloqueio: "migracao"))?.Codigo);

        a.Dados.AplicarEstadoDesejado(Desejado(bloqueio: "migracao")); // o mesmo: nada muda
        Assert.Equal(1, mudou);

        JsonObject semBloqueio = Desejado();
        semBloqueio["automations"]![0]!["dados"]!["bloqueio"] = null;
        a.Dados.AplicarEstadoDesejado(semBloqueio);
        Assert.Null(a.Dados.Local.Bloqueio(Chave));
        Assert.Equal(2, mudou);
    }

    [Fact]
    public void Passo_que_ficou_no_meio_vira_falha_na_proxima_partida()
    {
        string estado = Path.Combine(_pasta.Caminho, "a", "estado");
        var local = new RegistroDosDados(estado, _registro, TimeProvider.System);
        local.Comecar("pas_9", "op_1", Chave, new JsonObject
        {
            ["operacao_id"] = "op_1",
            ["passo"] = "pas_9",
            ["acao"] = "restaurar",
            ["chave"] = Chave,
            ["conjunto_id"] = "cnj_1",
            ["estado"] = "em_andamento",
            ["etapa"] = "preparando",
            ["em"] = "2026-12-11T12:00:00Z",
        });

        Agent a = NovoAgent("a");
        JsonObject fim = Assert.Single(a.Andamentos);
        Assert.Equal("falhou", Texto(fim, "estado"));
        Assert.Equal(CodigosDosDados.RotinaFalhou, Texto(fim, "codigo"));
        Assert.Empty(a.Dados.Local.SemFim());

        // Pedido de novo com o mesmo passo: o mesmo fim.
        Assert.True(a.Dados.Receber(Pedido("restaurar", "pas_9", new JsonObject { ["origem"] = new JsonObject { ["tipo"] = "backup", ["id"] = "bkp_1" } })));
        Assert.Equal(fim.ToJsonString(), a.Andamentos[^1].ToJsonString());
    }

    // ------------------------------------------------------------------ entre dois Agents

    [Fact]
    public async Task Exportar_e_receber_entre_dois_agents_e_descartar_limpa_so_a_operacao()
    {
        Agent origem = NovoAgent("origem");
        Agent destino = NovoAgent("destino");
        origem.Lancador.Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 3, ["dados_presentes"] = true };
        string token = TransferenciaTests.Token();
        string validade = Tempo.Formatar(DateTimeOffset.UtcNow.AddMinutes(5));

        JsonObject exportar = Pedido("exportar", "pas_1", new JsonObject
        {
            ["transferencia"] = new JsonObject { ["token"] = token, ["validade"] = validade },
        }, operacao: "op_copia");
        ValidadorDeSchema.Conferir("agent.dados.pedido", exportar);
        Assert.True(origem.Dados.Receber(exportar));
        await origem.Dados.Andamentos();
        Assert.Equal(["preparando", "exportando", "conferindo", "aguardando_destino", "fim"], origem.Andamentos.Select(x => Texto(x, "etapa")));
        JsonObject exportado = origem.Andamentos[^1];
        Assert.Equal("concluido", Texto(exportado, "estado"));
        JsonObject arquivo = exportado["resultado"]!["arquivo"]!.AsObject();
        JsonObject ouvindo = exportado["resultado"]!["ouvindo"]!.AsObject();
        Assert.DoesNotContain(token, string.Concat(origem.Andamentos.Select(x => x.ToJsonString())), StringComparison.Ordinal);

        JsonObject receber = Pedido("receber", "pas_2", new JsonObject
        {
            ["transferencia"] = new JsonObject
            {
                ["token"] = token,
                ["validade"] = validade,
                ["enderecos"] = ouvindo["enderecos"]!.DeepClone(),
                ["porta"] = ouvindo["porta"]!.DeepClone(),
                ["impressao"] = ouvindo["impressao"]!.DeepClone(),
                ["tamanho"] = arquivo["tamanho"]!.DeepClone(),
                ["sha256"] = arquivo["sha256"]!.DeepClone(),
            },
        }, operacao: "op_copia");
        ValidadorDeSchema.Conferir("agent.dados.pedido", receber);
        Assert.True(destino.Dados.Receber(receber));
        await destino.Dados.Andamentos();
        JsonObject recebido = destino.Andamentos[^1];
        Assert.Equal("concluido", Texto(recebido, "estado"));
        Assert.Equal(0, recebido["resultado"]!["retomado_de"]!.GetValue<long>());
        Assert.Equal(Texto(arquivo, "sha256"), Texto(recebido["resultado"]!["arquivo"], "sha256"));
        Assert.Contains(destino.Andamentos, x => Texto(x, "etapa") == "recebendo" && x["total"] is not null);
        string chegou = Path.Combine(destino.Dados.PastaDaTransferencia("op_copia"), DadosDasAutomacoes.ArquivoRecebido);
        Assert.Equal(Texto(arquivo, "sha256"), Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(chegou))));

        // descartar: a pasta da operação some; a pasta de dados da automação fica.
        string dadosDaAutomacao = Path.Combine(origem.Pasta, "dados-das-automacoes", Chave);
        Assert.True(Directory.Exists(dadosDaAutomacao));
        Assert.True(origem.Dados.Receber(Pedido("descartar", "pas_3", operacao: "op_copia")));
        await origem.Dados.Andamentos();
        Assert.Equal("concluido", Texto(origem.Andamentos[^1], "estado"));
        Assert.False(Directory.Exists(origem.Dados.PastaDaTransferencia("op_copia")));
        Assert.True(Directory.Exists(dadosDaAutomacao));
        await origem.Dados.PararAsync();
        await destino.Dados.PararAsync();
    }

    // ------------------------------------------------------------------ as rotinas do SDK

    [Fact]
    public async Task Rotina_le_o_resultado_do_sdk_e_apaga_a_pasta_de_trabalho()
    {
        var lancador = new LancadorDeManutencao(_eu) { Dados = new JsonObject { ["identidade"] = Identidade, ["estrutura"] = 3, ["dados_presentes"] = true } };
        RotinasDeManutencao rotinas = Rotinas(lancador, out VersaoParaManutencao versao);
        ResultadoDaManutencao r = await rotinas.RodarAsync(new PedidoDeManutencao("validar", Chave, Versao, versao, Identidade: Identidade,
            Ambiente: new Dictionary<string, string> { ["PORTAL_CONJUNTO_DE_DADOS"] = Identidade }), CancellationToken.None);

        Assert.True(r.Ok);
        Assert.Equal(Identidade, r.Identidade);
        Assert.Equal(3, r.Estrutura);
        Assert.True(r.DadosPresentes);
        Assert.Equal("acesso", Assert.Single(r.Verificacoes).Nome);
        PedidoDeLancamento lancado = Assert.Single(lancador.Pedidos);
        Assert.Equal(TestesDeProntidao.Partida, lancado.Argumentos[5]);
        Assert.Equal(versao.Python, lancado.Executavel);
        Assert.False(Directory.Exists(Path.GetDirectoryName(lancado.Argumentos[6])));
    }

    [Fact]
    public async Task Rotina_que_falha_traz_o_codigo_do_sdk_e_o_resto_vira_rotina_falhou()
    {
        var lancador = new LancadorDeManutencao(_eu);
        RotinasDeManutencao rotinas = Rotinas(lancador, out VersaoParaManutencao versao);
        var pedido = new PedidoDeManutencao("validar", Chave, Versao, versao);

        lancador.Responder = p => (Resultado(p, ok: false, codigo: "DADOS_SEM_DADOS"), 1);
        ResultadoDaManutencao semDados = await rotinas.RodarAsync(pedido, CancellationToken.None);
        Assert.False(semDados.Ok);
        Assert.Equal(CodigosDosDados.SemDados, semDados.Codigo);

        lancador.Responder = p => (Resultado(p, ok: true), 1); // ok no JSON, mas o código de saída diz que não
        Assert.Equal(CodigosDosDados.RotinaFalhou, (await rotinas.RodarAsync(pedido, CancellationToken.None)).Codigo);

        lancador.Responder = p => (Resultado(p, ok: false, codigo: "codigo inventado"), 1);
        Assert.Equal(CodigosDosDados.RotinaFalhou, (await rotinas.RodarAsync(pedido, CancellationToken.None)).Codigo);

        lancador.Responder = p => (new JsonObject { ["formato"] = "outro/1", ["ok"] = true }.ToJsonString(), 0);
        ResultadoDaManutencao foraDoFormato = await rotinas.RodarAsync(pedido, CancellationToken.None);
        Assert.False(foraDoFormato.Ok);
        Assert.Equal(CodigosDosDados.RotinaFalhou, foraDoFormato.Codigo);

        lancador.Responder = p => (Resultado(p, ok: true, acao: "backup"), 0); // respondeu outra ação
        Assert.False((await rotinas.RodarAsync(pedido, CancellationToken.None)).Ok);
    }

    [Fact]
    public async Task Rotina_nao_declarada_ou_sem_host_e_recusada()
    {
        RotinasDeManutencao rotinas = Rotinas(new LancadorDeManutencao(_eu), out VersaoParaManutencao versao);
        FalhaDosDados ausente = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            rotinas.RodarAsync(new PedidoDeManutencao("migrar", Chave, Versao, versao), CancellationToken.None));
        Assert.Equal(CodigosDosDados.RotinaAusente, ausente.Codigo);
        Assert.True(ausente.Recusado);

        var semHost = new RotinasDeManutencao(null, Path.Combine(_pasta.Caminho, "r"), _registro, TimeProvider.System);
        FalhaDosDados falha = await Assert.ThrowsAsync<FalhaDosDados>(() =>
            semHost.RodarAsync(new PedidoDeManutencao("validar", Chave, Versao, versao), CancellationToken.None));
        Assert.Equal(CodigosDosDados.SemHost, falha.Codigo);
    }

    // ------------------------------------------------------------------ apoio

    private sealed record Agent(string Pasta, string Pacote, DadosDasAutomacoes Dados, LancadorDeManutencao Lancador, List<JsonObject> Andamentos);

    private Agent NovoAgent(string nome, string[]? rotinas = null)
    {
        string pasta = Path.Combine(_pasta.Caminho, nome);
        string pacote = Path.Combine(pasta, "automacoes", Chave, Versao, "pacote");
        Directory.CreateDirectory(pacote);
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = pasta,
            NomeDaMaquina = "MAQ-" + nome,
            Hostname = "maq-" + nome,
            PortaDeTransferencia = 0,
        };
        var lancador = new LancadorDeManutencao(_eu);
        var descricao = new DescricaoDaVersao([], "1.3", false, [])
        {
            Rotinas = (rotinas ?? ["validar", "inicializar", "backup", "restaurar", "migrar", "diagnosticar"])
                .ToDictionary(r => r, r => $"rotinas:{r}", StringComparer.Ordinal),
            Persistencia = "banco_local",
            EstruturaDosDados = 3,
        };
        var versao = new VersaoParaManutencao(pacote, Path.Combine(pasta, "python.exe"), descricao);
        var dados = new DadosDasAutomacoes(config, new RegistroDosDados(config.PastaDoEstado, _registro, TimeProvider.System),
            new RotinasDeManutencao(lancador, pasta, _registro, TimeProvider.System), new VersoesFixas(versao), _registro, TimeProvider.System);
        var andamentos = new List<JsonObject>();
        dados.Ligar((tipo, payload) =>
        {
            Assert.Equal(DadosDasAutomacoes.TipoDoAndamento, tipo);
            ValidadorDeSchema.Conferir(tipo, payload);
            lock (andamentos)
            {
                andamentos.Add((JsonObject)payload.DeepClone());
            }
        }, () => DateTimeOffset.UtcNow);
        return new Agent(pasta, pacote, dados, lancador, andamentos);
    }

    private RotinasDeManutencao Rotinas(LancadorDeManutencao lancador, out VersaoParaManutencao versao)
    {
        string pasta = Path.Combine(_pasta.Caminho, "r");
        string pacote = Path.Combine(pasta, "pacote");
        Directory.CreateDirectory(pacote);
        versao = new VersaoParaManutencao(pacote, Path.Combine(pasta, "python.exe"), new DescricaoDaVersao([], "1.3", false, [])
        {
            Rotinas = new Dictionary<string, string>(StringComparer.Ordinal) { ["validar"] = "rotinas:validar" },
        });
        return new RotinasDeManutencao(lancador, pasta, _registro, TimeProvider.System);
    }

    private GerenteDeExecucoes Gerente(Agent agent, Func<JsonObject?>? desejado = null)
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = agent.Pasta,
            NomeDaMaquina = "MAQ-TESTE",
            Hostname = "maq-teste",
        };
        return new GerenteDeExecucoes(agent.Lancador, new PacotesDeAutomacao(config, TimeProvider.System, _registro), config, _registro,
            TimeProvider.System, () => false)
        {
            ConferirDados = oferta => agent.Dados.ConferirOferta(oferta, desejado?.Invoke()),
        };
    }

    private static JsonObject Pedido(string acao, string passo, JsonObject? argumentos = null, string operacao = "op_1")
    {
        var pedido = new JsonObject
        {
            ["operacao_id"] = operacao,
            ["passo"] = passo,
            ["acao"] = acao,
            ["chave"] = Chave,
            ["versao"] = Versao,
            ["conjunto"] = new JsonObject
            {
                ["id"] = "cnj_1",
                ["identidade"] = Identidade,
                ["tipo"] = "banco_local",
                ["tecnologia"] = "sqlite",
                ["estrutura"] = 3,
            },
        };
        if (argumentos is not null)
        {
            pedido["argumentos"] = argumentos;
        }

        return pedido;
    }

    private static JsonObject Desejado(string papel = "usa_principal", bool principalDisponivel = true, string? bloqueio = null)
    {
        var dados = new JsonObject
        {
            ["conjunto"] = "cnj_1",
            ["identidade"] = Identidade,
            ["papel"] = papel,
            ["estrutura"] = 3,
            ["tipo"] = "banco_compartilhado",
            ["bloqueio"] = bloqueio,
            ["principal_disponivel"] = principalDisponivel,
        };
        return new JsonObject
        {
            ["automations"] = new JsonArray(new JsonObject { ["kind"] = "A", ["key"] = Chave, ["version"] = Versao, ["dados"] = dados }),
        };
    }

    private static JsonObject Oferta()
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem["payload"]!.DeepClone().AsObject();
        oferta["execution_mode"] = "background";
        oferta["required_capabilities"] = new JsonArray();
        return oferta;
    }

    private static string? Codigo((string Tipo, JsonObject Payload)? resposta) => resposta?.Payload["rejection_code"]?.GetValue<string>();

    private static string? Texto(JsonNode? no, string campo) => no?[campo]?.GetValue<string>();

    /// <summary>A saída <c>biason-manutencao/1</c> que o SDK grava no arquivo de resultado.</summary>
    private static string Resultado(PedidoDeLancamento pedido, bool ok, string? codigo = null, string? acao = null, JsonObject? dados = null,
        JsonObject? arquivo = null)
    {
        var saida = new JsonObject
        {
            ["formato"] = RotinasDeManutencao.Formato,
            ["acao"] = acao ?? pedido.Argumentos[8],
            ["ok"] = ok,
            ["mensagem"] = ok ? "tudo certo" : "não deu",
            ["identidade"] = dados?["identidade"]?.DeepClone(),
            ["estrutura"] = dados?["estrutura"]?.DeepClone(),
            ["dados_presentes"] = dados?["dados_presentes"]?.DeepClone() ?? false,
            ["verificacoes"] = new JsonArray(new JsonObject { ["nome"] = "acesso", ["ok"] = ok, ["detalhe"] = "abriu" }),
        };
        if (codigo is not null)
        {
            saida["codigo"] = codigo;
        }

        if (arquivo is not null)
        {
            saida["arquivo"] = arquivo;
        }

        return saida.ToJsonString();
    }

    private sealed class VersoesFixas(VersaoParaManutencao versao) : IVersoesParaManutencao
    {
        public Task<VersaoParaManutencao?> LocalizarAsync(string chave, string versaoPedida, CancellationToken cancelamento) =>
            Task.FromResult<VersaoParaManutencao?>(chave == Chave && versaoPedida == Versao ? versao : null);
    }

    /// <summary>
    /// O host de sessão com o SDK de mentira: grava o resultado <c>biason-manutencao/1</c> no arquivo que o Agent passou
    /// (e, no backup, o arquivo pedido em <c>--arquivo</c>).
    /// </summary>
    private sealed class LancadorDeManutencao(string sid) : ILancador
    {
        public ContaDeExecucao? Conta => new(sid, Interativa: true);

        public List<PedidoDeLancamento> Pedidos { get; } = [];

        /// <summary>O que a rotina "lê" dos dados (identidade, estrutura, dados_presentes).</summary>
        public JsonObject Dados { get; set; } = new() { ["dados_presentes"] = false };

        public Func<PedidoDeLancamento, (string Saida, int Codigo)>? Responder { get; set; }

        public Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento)
        {
            lock (Pedidos)
            {
                Pedidos.Add(pedido);
            }

            (string saida, int codigo) = Responder?.Invoke(pedido) ?? Padrao(pedido);
            File.WriteAllText(pedido.Argumentos[6], saida);
            return Task.FromResult<IProcessoLancado>(new Processo(new Termino(codigo, MotivoDoTermino.Normal)));
        }

        private (string, int) Padrao(PedidoDeLancamento pedido)
        {
            JsonObject? arquivo = null;
            int indice = pedido.Argumentos.ToList().IndexOf("--arquivo");
            if (pedido.Argumentos[8] == "backup" && indice > 0)
            {
                string caminho = pedido.Argumentos[indice + 1];
                byte[] conteudo = RandomNumberGenerator.GetBytes(700_000);
                File.WriteAllBytes(caminho, conteudo);
                arquivo = new JsonObject
                {
                    ["caminho"] = caminho,
                    ["tamanho"] = conteudo.Length,
                    ["sha256"] = Convert.ToHexStringLower(SHA256.HashData(conteudo)),
                };
            }

            return (Resultado(pedido, ok: true, dados: Dados, arquivo: arquivo), 0);
        }
    }

    private sealed class Processo(Termino termino) : IProcessoLancado
    {
        public int Pid => 4242;

        public Task<Termino> Terminou { get; } = Task.FromResult(termino);

        public Task PararAsync() => Task.CompletedTask;
    }
}
