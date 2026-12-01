using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Comandos;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Versoes;
using Biason.Agent.Service;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 4: o Portal Biason se atualiza sozinho. A versão no disco só roda conferida; o núcleo recusa versão sem
/// assinatura válida ou abaixo do piso; o vigia troca, observa, confirma ou volta para a anterior; processo morto no
/// meio da troca não quebra.
/// </summary>
public sealed class VersoesTests : IDisposable
{
    private static readonly DateTimeOffset Agora = new(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);

    private readonly PastaTemporaria _pasta = new();
    private readonly RelogioDeTeste _relogio = new(Agora);
    private readonly PublicacaoDeTeste _publicacao = new();
    private readonly Registro _registro;

    public VersoesTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", _relogio, noConsole: false, noWindows: false);
        File.WriteAllText(ArquivoDaRaiz, _publicacao.RaizPem);
    }

    private string Dados => _pasta.Caminho;

    private string ArquivoDaRaiz => Path.Combine(_pasta.Caminho, "raiz.pem");

    public void Dispose()
    {
        _registro.Dispose();
        _publicacao.Dispose();
        _pasta.Dispose();
    }

    // ------------------------------------------------------------------ versão no disco

    [Fact]
    public void Versao_no_disco_so_vale_com_cada_arquivo_igual_ao_manifesto_e_nenhum_a_mais()
    {
        string pasta = _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        ManifestoVerificado ok = VersaoInstalada.Conferir(pasta, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.3.0");
        Assert.Equal("0.3.0", ok.Manifesto.Versao);

        // Declaração já vencida não derruba a versão aceita antes (a validade conta de quando ela foi emitida).
        string antiga = _publicacao.NoDisco(Dados, "0.2.0", Agora.AddYears(-3));
        VersaoInstalada.Conferir(antiga, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.2.0");

        // A pasta com o nome de outra versão não vale.
        Recusa(CodigoDeRecusa.ManifestoInvalido, () => VersaoInstalada.Conferir(pasta, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.3.1"));

        // Sem a raiz pinada, nada roda.
        Recusa(CodigoDeRecusa.RaizInvalida, () => VersaoInstalada.Conferir(pasta, null, TipoDePublicacao.Agent, "portal-biason", "0.3.0"));

        // Uma DLL plantada ao lado, um arquivo trocado, um arquivo que sumiu.
        string plantada = Path.Combine(pasta, "nucleo", "version.dll");
        File.WriteAllText(plantada, "dll de fora");
        Recusa(CodigoDeRecusa.HashDiferente, () => VersaoInstalada.Conferir(pasta, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.3.0"));
        File.Delete(plantada);

        string exe = Path.Combine(pasta, "nucleo", "PortalBiason.Nucleo.exe");
        File.WriteAllText(exe, "MZ nucleo 0.3.X"); // mesmo tamanho, outro conteúdo
        Recusa(CodigoDeRecusa.HashDiferente, () => VersaoInstalada.Conferir(pasta, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.3.0"));
        File.Delete(exe);
        Recusa(CodigoDeRecusa.HashDiferente, () => VersaoInstalada.Conferir(pasta, _publicacao.RaizPem, TipoDePublicacao.Agent, "portal-biason", "0.3.0"));
    }

    // ------------------------------------------------------------------ o núcleo recusa antes de baixar o pacote

    [Fact]
    public void Nucleo_recusa_versao_sem_assinatura_valida_ou_abaixo_do_piso()
    {
        byte[] declaracao = _publicacao.Declaracao(Agora.AddDays(-1));
        var arquivos = PublicacaoDeTeste.Arquivos("0.3.0");

        (byte[] boa, _) = _publicacao.Versao("0.3.0", arquivos, versaoMinima: "0.2.0");
        var (_, manifesto, piso) = Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, _publicacao.RaizPem, _relogio, 0, "0.1.0", "0.2.0", "0.3.0");
        Assert.Equal("0.3.0", manifesto.Manifesto.Versao);
        Assert.Equal("0.2.0", piso);

        // Assinada pela chave de conteúdo (papel errado), por uma chave que ninguém declarou, ou mexida depois de assinar.
        (byte[] deConteudo, _) = _publicacao.Versao("0.3.0", arquivos, chave: _publicacao.Conteudo);
        Recusa(CodigoDeRecusa.PapelErrado, () => Conferir(deConteudo, declaracao));
        using var estranha = System.Security.Cryptography.ECDsa.Create(System.Security.Cryptography.ECCurve.NamedCurves.nistP256);
        (byte[] deFora, _) = _publicacao.Versao("0.3.0", arquivos, chave: estranha);
        Recusa(CodigoDeRecusa.ChaveDesconhecida, () => Conferir(deFora, declaracao));
        (byte[] mexida, _) = _publicacao.Versao("0.3.0", arquivos, mexerDepoisDeAssinar: m => m["versao_minima"] = "0.0.1");
        Recusa(CodigoDeRecusa.AssinaturaInvalida, () => Conferir(mexida, declaracao));
        JsonObject semAssinatura = JsonNode.Parse(boa)!.AsObject();
        semAssinatura["assinaturas"] = new JsonArray();
        Recusa(CodigoDeRecusa.ManifestoInvalido, () => Conferir(Encoding.UTF8.GetBytes(semAssinatura.ToJsonString()), declaracao));

        // Abaixo do piso guardado aqui, ou do que o Portal mandou, ou da própria versão mínima.
        Recusa(CodigoDeRecusa.AbaixoDoPiso, () => Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, _publicacao.RaizPem, _relogio, 0, "0.4.0", null, "0.3.0"));
        Recusa(CodigoDeRecusa.AbaixoDoPiso, () => Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, _publicacao.RaizPem, _relogio, 0, null, "0.5.0", "0.3.0"));
        (byte[] contraOPiso, _) = _publicacao.Versao("0.3.0", arquivos, versaoMinima: "0.4.0");
        Recusa(CodigoDeRecusa.AbaixoDoPiso, () => Conferir(contraOPiso, declaracao));

        // Outra versão que a pedida, declaração de sequência mais antiga que a vista, sem raiz.
        Recusa(CodigoDeRecusa.ManifestoInvalido, () => Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, _publicacao.RaizPem, _relogio, 0, null, null, "0.3.1"));
        Recusa(CodigoDeRecusa.DeclaracaoAntiga, () => Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, _publicacao.RaizPem, _relogio, 2, null, null, "0.3.0"));
        Recusa(CodigoDeRecusa.RaizInvalida, () => Versoes.Atualizador.ConferirAntesDoPacote(boa, declaracao, null, _relogio, 0, null, null, "0.3.0"));
    }

    private void Conferir(byte[] envelope, byte[] declaracao)
    {
        Versoes.Atualizador.ConferirAntesDoPacote(envelope, declaracao, _publicacao.RaizPem, _relogio, 0, null, null, "0.3.0");
    }

    // ------------------------------------------------------------------ o vigia

    [Fact]
    public void Vigia_aplica_a_troca_pedida_observa_e_confirma_quando_a_versao_conecta()
    {
        _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        VersoesNoDisco.PedirTroca(Dados, "0.3.0");
        VersoesDoVigia vigia = Vigia();

        NucleoEscolhido escolhido = vigia.Escolher();
        Assert.Equal("0.3.0", escolhido.Versao);
        Assert.Equal(VersoesNoDisco.NucleoDaVersao(Dados, "0.3.0"), escolhido.Executavel);
        Assert.Null(VersoesNoDisco.LerProxima(Dados));
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        Assert.True(ponteiro.EmObservacao);
        Assert.Null(ponteiro.Anterior); // antes rodava o do instalador

        // Ainda sem conectar, dentro do prazo: segue. Conectou: ainda em observação até o fim do prazo.
        _relogio.Avancar(TimeSpan.FromMinutes(1));
        Assert.Equal(DecisaoDaObservacao.Seguir, vigia.Observar(escolhido));
        VersoesNoDisco.MarcarConectou(Dados, "0.3.0", _relogio.GetUtcNow());
        Assert.Equal(DecisaoDaObservacao.Seguir, vigia.Observar(escolhido));
        Assert.True(VersoesNoDisco.LerPonteiro(Dados).Conectou);

        _publicacao.NoDisco(Dados, "0.1.9", Agora.AddDays(-1)); // uma versão antiga sobrando no disco
        _relogio.Avancar(TimeSpan.FromMinutes(15));
        Assert.Equal(DecisaoDaObservacao.Confirmada, vigia.Observar(escolhido));
        Assert.False(VersoesNoDisco.LerPonteiro(Dados).EmObservacao);
        Assert.False(Directory.Exists(VersoesNoDisco.PastaDaVersao(Dados, "0.1.9")));
        Assert.True(Directory.Exists(VersoesNoDisco.PastaDaVersao(Dados, "0.3.0")));

        // Caiu depois de confirmada: não volta (só reinicia).
        Assert.False(vigia.VoltarSeEmObservacao(escolhido, VersoesDoVigia.NucleoCaiu));
        Assert.Equal("0.3.0", vigia.Escolher().Versao);
    }

    [Fact]
    public void Vigia_volta_para_a_anterior_quando_a_versao_nova_falha_no_eco()
    {
        _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        _publicacao.NoDisco(Dados, "0.4.0", Agora.AddDays(-1));
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.3.0", null, null, false, []));
        VersoesDoVigia vigia = Vigia();
        VersoesNoDisco.PedirTroca(Dados, "0.4.0");
        NucleoEscolhido quatro = vigia.Escolher();
        VersoesNoDisco.MarcarConectou(Dados, "0.4.0", _relogio.GetUtcNow());

        // Um eco de antes da observação (ou de outra versão) não conta; o ok desta versão não decide sozinho.
        VersoesNoDisco.MarcarAutoTeste(Dados, "0.4.0", ok: false, _relogio.GetUtcNow().AddMinutes(-30));
        Assert.Equal(DecisaoDaObservacao.Seguir, vigia.Observar(quatro));
        _relogio.Avancar(TimeSpan.FromMinutes(2));
        VersoesNoDisco.MarcarAutoTeste(Dados, "0.3.0", ok: false, _relogio.GetUtcNow());
        Assert.Equal(DecisaoDaObservacao.Seguir, vigia.Observar(quatro));
        VersoesNoDisco.MarcarAutoTeste(Dados, "0.4.0", ok: true, _relogio.GetUtcNow());
        Assert.Equal(DecisaoDaObservacao.Seguir, vigia.Observar(quatro));

        // O eco desta versão falhou durante a observação: volta para a anterior, com o código.
        VersoesNoDisco.MarcarAutoTeste(Dados, "0.4.0", ok: false, _relogio.GetUtcNow());
        Assert.Equal(DecisaoDaObservacao.VoltarAutoTesteFalhou, vigia.Observar(quatro));
        Assert.True(vigia.VoltarSeEmObservacao(quatro, VersoesDoVigia.AutoTesteFalhou));
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        Assert.Equal("0.3.0", ponteiro.Atual);
        Assert.Equal(VersoesDoVigia.AutoTesteFalhou, ponteiro.Ruim("0.4.0")!.Codigo);
    }

    [Fact]
    public void Vigia_volta_para_a_anterior_quando_a_versao_nova_nao_conecta_ou_cai()
    {
        _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        _publicacao.NoDisco(Dados, "0.4.0", Agora.AddDays(-1));
        _publicacao.NoDisco(Dados, "0.5.0", Agora.AddDays(-1));
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.3.0", null, null, false, []));
        VersoesDoVigia vigia = Vigia();

        // 0.4 não conecta em 5 min: volta para a 0.3 e fica marcada como ruim.
        VersoesNoDisco.PedirTroca(Dados, "0.4.0");
        NucleoEscolhido quatro = vigia.Escolher();
        Assert.Equal("0.4.0", quatro.Versao);
        Assert.Equal("0.3.0", VersoesNoDisco.LerPonteiro(Dados).Anterior);
        _relogio.Avancar(TimeSpan.FromMinutes(6));
        Assert.Equal(DecisaoDaObservacao.VoltarNaoConectou, vigia.Observar(quatro));
        Assert.True(vigia.VoltarSeEmObservacao(quatro, VersoesDoVigia.NucleoNaoConectou));
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        Assert.Equal("0.3.0", ponteiro.Atual);
        Assert.Equal(VersoesDoVigia.NucleoNaoConectou, ponteiro.Ruim("0.4.0")!.Codigo);
        Assert.Equal("0.3.0", vigia.Escolher().Versao);

        // 0.5 cai em observação: volta para a 0.3 também.
        VersoesNoDisco.PedirTroca(Dados, "0.5.0");
        NucleoEscolhido cinco = vigia.Escolher();
        Assert.True(vigia.VoltarSeEmObservacao(cinco, VersoesDoVigia.NucleoCaiu));
        ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        Assert.Equal("0.3.0", ponteiro.Atual);
        Assert.Equal(["0.4.0", "0.5.0"], ponteiro.Ruins.Select(r => r.Versao));
    }

    [Fact]
    public void Vigia_nao_sobe_versao_que_nao_confere_e_volta_ate_o_nucleo_do_instalador()
    {
        string tres = _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        _publicacao.NoDisco(Dados, "0.4.0", Agora.AddDays(-1));
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.4.0", "0.3.0", null, false, []));
        File.WriteAllText(Path.Combine(VersoesNoDisco.PastaDaVersao(Dados, "0.4.0"), "nucleo", "PortalBiason.Nucleo.exe"), "MZ trocado");
        VersoesDoVigia vigia = Vigia();

        Assert.Equal("0.3.0", vigia.Escolher().Versao);
        Assert.Equal(VersoesDoVigia.NucleoAlterado, VersoesNoDisco.LerPonteiro(Dados).Ruim("0.4.0")!.Codigo);

        File.Delete(Path.Combine(tres, "manifesto-assinado.json"));
        NucleoEscolhido escolhido = vigia.Escolher();
        Assert.Null(escolhido.Versao);
        Assert.Equal(NucleoDoInstalador, escolhido.Executavel);

        // Troca pedida para uma versão que não confere: continua onde está, e a pedida fica ruim.
        VersoesNoDisco.PedirTroca(Dados, "0.4.0");
        Assert.Null(vigia.Escolher().Versao);
        Assert.Null(VersoesNoDisco.LerProxima(Dados));
    }

    [Fact]
    public void Processo_morto_depois_de_gravar_o_ponteiro_so_apaga_a_troca_pedida()
    {
        _publicacao.NoDisco(Dados, "0.3.0", Agora.AddDays(-1));
        DateTimeOffset desde = Agora.AddMinutes(-2);
        // O vigia gravou o ponteiro e morreu antes de apagar o pedido.
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.3.0", null, desde, false, []));
        VersoesNoDisco.PedirTroca(Dados, "0.3.0");

        NucleoEscolhido escolhido = Vigia().Escolher();
        Assert.Equal("0.3.0", escolhido.Versao);
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);
        Assert.Equal(desde, ponteiro.ObservandoDesde); // a observação continua de onde estava
        Assert.Null(VersoesNoDisco.LerProxima(Dados));
    }

    [Fact]
    public void Instalador_igual_ou_mais_novo_que_a_versao_apontada_passa_na_frente()
    {
        // O "núcleo do instalador" aqui é o próprio PortalBiason.Nucleo.dll destes testes (a versão do Directory.Build.props).
        _publicacao.NoDisco(Dados, "0.0.1", Agora.AddDays(-1));
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.0.1", null, null, false, []));
        string instalador = typeof(Nucleo).Assembly.Location;
        var vigia = new VersoesDoVigia(Configuracao(instalador), _registro, _relogio);

        NucleoEscolhido escolhido = vigia.Escolher();
        Assert.Null(escolhido.Versao);
        Assert.Equal(instalador, escolhido.Executavel);
        Assert.Null(VersoesNoDisco.LerPonteiro(Dados).Atual);
    }

    private string NucleoDoInstalador => Path.Combine(_pasta.Caminho, "instalador", "PortalBiason.Nucleo.exe");

    private VersoesDoVigia Vigia() => new(Configuracao(NucleoDoInstalador), _registro, _relogio);

    private ConfiguracaoDoVigia Configuracao(string nucleo) => new()
    {
        Nucleo = nucleo,
        PastaDeDados = Dados,
        ArgumentosDoNucleo = [],
        ArquivoDaRaiz = ArquivoDaRaiz,
    };

    // ------------------------------------------------------------------ o núcleo: estado desejado e decisões

    [Fact]
    public async Task Nucleo_guarda_o_estado_desejado_mais_novo_e_decide_sem_voltar_de_versao()
    {
        Atualizador atualizador = NovoAtualizador("0.3.0");
        Assert.Null(atualizador.Receber(new JsonObject { ["revision"] = 1 }));
        Assert.True(atualizador.Receber(Desejado(2, "0.3.0")));
        Assert.False(atualizador.Receber(Desejado(1, "0.4.0"))); // revisão mais antiga: fica a guardada
        Assert.False(atualizador.Receber(Desejado(2, "0.4.0")));

        var contados = new List<JsonObject>();
        // Já na versão pedida: ok, e a revisão conta como aplicada.
        Assert.Equal(DesfechoDaAtualizacao.Nada, await Convergir(atualizador, contados));
        Assert.Equal("ok", Item(contados[^1])["state"]!.GetValue<string>());
        Assert.Equal(2, atualizador.RevisaoAplicada);

        // Pedida uma versão mais velha: não volta.
        Assert.True(atualizador.Receber(Desejado(3, "0.2.0")));
        Assert.Equal(DesfechoDaAtualizacao.Nada, await Convergir(atualizador, contados, contarDeNovo: true));
        Assert.Equal("0.3.0", Item(contados[^1])["version"]!.GetValue<string>());
        Assert.Equal(3, atualizador.RevisaoAplicada);

        // Pedida uma versão que já voltou para a anterior aqui: conta "voltou_para_anterior" com o código do vigia.
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao(null, null, null, false, [new VersaoRuim("0.4.0", "NUCLEO_CAIU", Agora)]));
        Assert.True(atualizador.Receber(Desejado(4, "0.4.0")));
        Assert.Equal(DesfechoDaAtualizacao.Nada, await Convergir(atualizador, contados));
        JsonObject item = Item(contados[^1]);
        Assert.Equal(("voltou_para_anterior", "0.4.0", "NUCLEO_CAIU"),
            (item["state"]!.GetValue<string>(), item["version"]!.GetValue<string>(), item["error_code"]!.GetValue<string>()));

        // Sem mudança, não conta de novo (a fila não enche).
        int antes = contados.Count;
        await Convergir(atualizador, contados);
        Assert.Equal(antes, contados.Count);

        // Cada andamento vai no formato do contrato.
        foreach (JsonObject andamento in contados)
        {
            Assert.Equal(4, andamento.Count);
            Assert.Equal("agent", Item(andamento)["kind"]!.GetValue<string>());
            Assert.Equal("portal-biason", Item(andamento)["key"]!.GetValue<string>());
        }
    }

    [Fact]
    public async Task Versao_em_observacao_conta_em_observacao()
    {
        Atualizador atualizador = NovoAtualizador("0.3.0");
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.3.0", null, Agora, false, []));
        atualizador.Receber(Desejado(1, "0.3.0"));
        var contados = new List<JsonObject>();
        Assert.Equal(DesfechoDaAtualizacao.EmObservacao, await Convergir(atualizador, contados));
        Assert.Equal("em_observacao", Item(contados[^1])["state"]!.GetValue<string>());
        Assert.Equal(0, atualizador.RevisaoAplicada);

        // O vigia confirmou: na próxima volta conta "ok" e a revisão fica aplicada.
        VersoesNoDisco.GravarPonteiro(Dados, new PonteiroDaVersao("0.3.0", null, null, true, []));
        Assert.Equal(DesfechoDaAtualizacao.Nada, await Convergir(atualizador, contados));
        Assert.Equal("ok", Item(contados[^1])["state"]!.GetValue<string>());
        Assert.Equal(1, atualizador.RevisaoAplicada);
    }

    [Fact]
    public void Estado_desejado_pelo_comando_e_oferta_recusada_com_agent_updating_durante_a_troca()
    {
        Atualizador atualizador = NovoAtualizador("0.3.0");
        using var fila = new FilaLocal(Path.Combine(_pasta.Caminho, "fila"), _relogio);
        // Antes do expires_at dos exemplos do contrato.
        var tratador = new TratadorDeComandos(fila, () => new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero), () => new JsonObject(), atualizador);
        JsonObject comando = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "agent.desired_state.json").Mensagem;
        ResultadoDoComando resultado = tratador.Tratar(comando);
        Assert.Equal("received", resultado.Ack!.Payload["status"]!.GetValue<string>());
        Assert.True(File.Exists(Path.Combine(_pasta.Caminho, "estado", "estado-desejado.json")));

        JsonObject invalido = comando.DeepClone().AsObject();
        invalido["command"]!["command_id"] = "cmd_outro_0000000000000000000000000000";
        invalido["payload"]!["agent"] = new JsonObject { ["version"] = "nao-e-versao", ["minimum_version"] = "0.1.0" };
        Assert.Equal("INVALID", tratador.Tratar(invalido).Ack!.Payload["reason_code"]!.GetValue<string>());

        atualizador.Atualizando = true;
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem;
        (string _, JsonObject recusa) = Assert.Single(tratador.Tratar(oferta).ParaAFila);
        Assert.Equal("AGENT_UPDATING", recusa["rejection_code"]!.GetValue<string>());
        var codigos = Contratos.Ler("errors", "rejection-codes.json")["enum"]!.AsArray().Select(c => c!.GetValue<string>());
        Assert.Contains("AGENT_UPDATING", codigos);
    }

    private Atualizador NovoAtualizador(string versao)
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = Dados,
            NomeDaMaquina = "TESTE",
            Hostname = "teste",
            ArquivoDaRaiz = ArquivoDaRaiz,
        };
        return new Atualizador(config, _registro, _relogio, versao);
    }

    private static JsonObject Desejado(long revisao, string versao) => new()
    {
        ["machine_id"] = "mch_teste",
        ["revision"] = revisao,
        ["issued_at"] = "2026-11-30T12:00:00Z",
        ["machine_type"] = "dedicada",
        ["ring"] = "piloto",
        ["agent"] = new JsonObject { ["version"] = versao, ["minimum_version"] = "0.0.0" },
        ["runtimes"] = new JsonArray(),
        ["browsers"] = new JsonArray(),
        ["automations"] = new JsonArray(),
        ["person_hours"] = null,
        ["background_concurrency"] = 2,
    };

    private static Task<DesfechoDaAtualizacao> Convergir(Atualizador atualizador, List<JsonObject> contados, bool contarDeNovo = false) =>
        atualizador.ConvergirAsync(null!, () => null, contados.Add, contarDeNovo, CancellationToken.None);

    private static JsonObject Item(JsonObject andamento) => andamento["items"]!.AsArray().Single()!.AsObject();

    private static void Recusa(CodigoDeRecusa esperado, Action acao)
    {
        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(acao);
        Assert.Equal(esperado, recusa.Codigo);
    }
}
