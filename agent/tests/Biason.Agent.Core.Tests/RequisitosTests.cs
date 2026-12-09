using System.Net;
using System.Net.Sockets;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Requisitos;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 3: as regras de detecção e as faixas de versão passam pelos casos comuns ao Portal
/// (<c>contracts/desired-state/v1/deteccao-casos.json</c>, lido do repositório), e a conferência antes de preparar diz
/// o que falta (programa fora da faixa, Windows sem área de trabalho, acesso que não conecta) sem barrar o que não dá para
/// conferir.
/// </summary>
public sealed class RequisitosTests
{
    private static JsonObject Vetores => Contratos.Ler("desired-state", "v1", "deteccao-casos.json").AsObject();

    public static TheoryData<string> Casos() => new(Vetores["casos"]!.AsArray().Select(c => c!["nome"]!.GetValue<string>()));

    public static TheoryData<string, string, bool> Versoes()
    {
        var dados = new TheoryData<string, string, bool>();
        foreach (JsonNode? versao in Vetores["versoes"]!.AsArray())
        {
            dados.Add(versao!["instalada"]!.GetValue<string>(), versao["faixa"]!.GetValue<string>(), versao["atende"]!.GetValue<bool>());
        }

        return dados;
    }

    [Theory]
    [MemberData(nameof(Casos))]
    public void Caso_comum_com_o_Portal(string nome)
    {
        JsonObject vetores = Vetores;
        JsonObject caso = vetores["casos"]!.AsArray().Single(c => c!["nome"]!.GetValue<string>() == nome)!.AsObject();
        ProgramaPedido pedido = ProgramaPedido.De(caso["requisito"])!;
        JsonObject esperado = caso["esperado"]!.AsObject();

        ResultadoDaDeteccao resultado = Deteccao.Avaliar(pedido, vetores["inventario"]!.AsObject());

        Assert.Equal(esperado["encontrado"]!.GetValue<bool>(), resultado.Encontrado);
        Assert.Equal(esperado["versao"]?.GetValue<string>(), resultado.Versao);
        Assert.Equal(esperado["atende"]?.GetValue<bool>(), resultado.Atende);
    }

    [Theory]
    [MemberData(nameof(Versoes))]
    public void Faixa_de_versao_comum_com_o_Portal(string instalada, string faixa, bool atende)
    {
        Assert.Equal(atende, FaixaDeVersao.Cabe(instalada, faixa));
    }

    [Fact]
    public void Todos_os_casos_do_arquivo_entram_nos_testes()
    {
        Assert.NotEmpty(Casos());
        Assert.Equal(Vetores["versoes"]!.AsArray().Count, Versoes().Count);
    }

    [Theory]
    [InlineData("(a+)+$", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa!")]
    [InlineData("([", "qualquer")]
    public void Expressao_lenta_ou_invalida_nao_acha(string padrao, string texto)
    {
        Assert.False(Deteccao.Casa(padrao, texto));
    }

    [Fact]
    public void Faixa_fora_do_formato_nao_cabe()
    {
        Assert.False(FaixaDeVersao.Cabe("16.0", "16"));
        Assert.False(FaixaDeVersao.Cabe("16.0", ">=dezesseis"));
        Assert.False(FaixaDeVersao.Cabe("2.0", "~=2"));
        Assert.True(FaixaDeVersao.Cabe("99999999999999999999999.1", ">99999999999999999999998"));
    }

    [Theory]
    [InlineData("https://cav.receita.fazenda.gov.br", "cav.receita.fazenda.gov.br", 443)]
    [InlineData("https://portal.biason.local:8443/api/v1", "portal.biason.local", 8443)]
    [InlineData("http://intranet.biason.local/caminho", "intranet.biason.local", 80)]
    [InlineData("sqlserver.biason.local:1433", "sqlserver.biason.local", 1433)]
    [InlineData(" 10.0.0.5:5432 ", "10.0.0.5", 5432)]
    public void Acesso_vira_host_e_porta(string acesso, string host, int porta)
    {
        Assert.Equal((host, porta), ConferenciaDosRequisitos.Endereco(acesso));
    }

    [Theory]
    [InlineData("sem-porta")]
    [InlineData("ftp://arquivos.biason.local")]
    [InlineData("host:99999")]
    [InlineData("host:")]
    [InlineData("com espaco:80")]
    public void Acesso_fora_do_formato_nao_vira_endereco(string acesso)
    {
        Assert.Null(ConferenciaDosRequisitos.Endereco(acesso));
    }

    [Fact]
    public async Task Programa_fora_da_faixa_vira_motivo_e_componente_sem_regras_nao_barra()
    {
        var conferencia = new ConferenciaDosRequisitos(() => Perfil(sessao: true, ("EXCEL.EXE", "15.0.5023.1000")), SempreConecta);
        IReadOnlyList<MotivoDeNaoAtender> motivos = await conferencia.ConferirAsync(Requisitos(
            "segundo_plano",
            Programa("excel", ">=16", obrigatorio: true, "Microsoft Excel", ("executavel", "excel.exe")),
            Programa("acrobat", null, obrigatorio: true, "Adobe Acrobat", ("programa", "^Adobe Acrobat")),
            Programa("leitor", null, obrigatorio: false, null, ("programa", "^Leitor")),
            Programa("dominio", null, obrigatorio: true, null)), CancellationToken.None);

        Assert.Equal(
            [
                new MotivoDeNaoAtender("excel >=16", "Achado EXCEL.EXE 15.0.5023.1000: a versão não cabe em >=16."),
                new MotivoDeNaoAtender("acrobat", "Adobe Acrobat não foi achado nesta máquina."),
            ],
            motivos);
    }

    [Fact]
    public async Task Tela_e_navegador_precisam_de_area_de_trabalho()
    {
        var semSessao = new ConferenciaDosRequisitos(() => Perfil(sessao: false), SempreConecta);
        MotivoDeNaoAtender tela = Assert.Single(await semSessao.ConferirAsync(Requisitos("tela"), CancellationToken.None));
        Assert.Equal("modo tela", tela.Requisito);
        Assert.Contains("área de trabalho", tela.Detalhe, StringComparison.Ordinal);
        Assert.Single(await semSessao.ConferirAsync(Requisitos("navegador"), CancellationToken.None));
        Assert.Empty(await semSessao.ConferirAsync(Requisitos("segundo_plano"), CancellationToken.None));

        var comSessao = new ConferenciaDosRequisitos(() => Perfil(sessao: true), SempreConecta);
        Assert.Empty(await comSessao.ConferirAsync(Requisitos("tela"), CancellationToken.None));
    }

    [Fact]
    public async Task Sem_inventario_os_programas_nao_barram()
    {
        var conferencia = new ConferenciaDosRequisitos(() => null, SempreConecta);
        Assert.Empty(await conferencia.ConferirAsync(
            Requisitos("tela", Programa("excel", ">=16", obrigatorio: true, null, ("executavel", "excel.exe"))), CancellationToken.None));
    }

    [Fact]
    public async Task Acesso_que_nao_conecta_vira_motivo_pela_conexao_tcp_de_verdade()
    {
        var aberta = new TcpListener(IPAddress.Loopback, 0);
        aberta.Start();
        int portaAberta = ((IPEndPoint)aberta.LocalEndpoint).Port;
        var fechada = new TcpListener(IPAddress.Loopback, 0);
        fechada.Start();
        int portaFechada = ((IPEndPoint)fechada.LocalEndpoint).Port;
        fechada.Stop();
        try
        {
            var conferencia = new ConferenciaDosRequisitos(() => Perfil(sessao: true));
            JsonObject requisitos = Requisitos("segundo_plano");
            requisitos["acessos"] = new JsonArray($"127.0.0.1:{portaAberta}", $"127.0.0.1:{portaFechada}", $"https://127.0.0.1:{portaFechada}/x", "fora do formato");

            IReadOnlyList<MotivoDeNaoAtender> motivos = await conferencia.ConferirAsync(requisitos, CancellationToken.None);

            Assert.Equal([$"127.0.0.1:{portaFechada}", $"https://127.0.0.1:{portaFechada}/x"], motivos.Select(m => m.Requisito));
            Assert.All(motivos, m => Assert.False(string.IsNullOrWhiteSpace(m.Detalhe)));
        }
        finally
        {
            aberta.Stop();
        }
    }

    [Fact]
    public async Task Motivos_ficam_nos_limites_do_contrato()
    {
        var conferencia = new ConferenciaDosRequisitos(() => Perfil(sessao: true), (_, _, _) => Task.FromResult<string?>(new string('x', 500)));
        JsonObject requisitos = Requisitos("segundo_plano");
        requisitos["acessos"] = new JsonArray(Enumerable.Range(1, 30).Select(i => (JsonNode?)$"host{i}-{new string('h', 130)}.local:{i}").ToArray());

        IReadOnlyList<MotivoDeNaoAtender> motivos = await conferencia.ConferirAsync(requisitos, CancellationToken.None);

        Assert.Equal(ConferenciaDosRequisitos.MaximoDeMotivos, motivos.Count);
        Assert.All(motivos, m => Assert.True(m.Requisito.Length <= 120 && m.Detalhe.Length <= 300));
    }

    [Fact]
    public void Requisitos_do_exemplo_do_contrato_sao_lidos()
    {
        JsonObject desejado = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "agent.desired_state.json").Mensagem["payload"]!.AsObject();
        JsonObject requisitos = desejado["automations"]!.AsArray()[1]!["requisitos"]!.AsObject();
        var programas = requisitos["programas"]!.AsArray().Select(ProgramaPedido.De).ToList();
        Assert.Equal(new RegraDeDeteccao("executavel", "excel.exe"), Assert.Single(programas[0]!.Regras));
        Assert.Equal(">=16", programas[0]!.Versao);
        Assert.True(programas[0]!.Obrigatorio);
        Assert.False(programas[1]!.Obrigatorio);
        Assert.Empty(programas[1]!.Regras);
    }

    internal static Task<string?> SempreConecta(string host, int porta, CancellationToken cancelamento) => Task.FromResult<string?>(null);

    internal static JsonObject Perfil(bool sessao, params (string Nome, string Versao)[] executaveis) => new()
    {
        ["observed_at"] = "2026-11-30T12:00:00.000Z",
        ["hostname"] = "maquina",
        ["interactive_session_supported"] = sessao,
        ["inventario"] = new JsonObject
        {
            ["programas"] = new JsonArray(new JsonObject { ["nome"] = "Leitor Novo", ["versao"] = "11.2" }),
            ["executaveis"] = new JsonArray(executaveis.Select(e => (JsonNode?)new JsonObject { ["nome"] = e.Nome, ["versao"] = e.Versao }).ToArray()),
        },
    };

    internal static JsonObject Requisitos(string modo, params JsonObject[] programas) => new()
    {
        ["modo"] = modo,
        ["programas"] = new JsonArray(programas.Select(p => (JsonNode?)p).ToArray()),
    };

    internal static JsonObject Programa(string chave, string? versao, bool obrigatorio, string? nome, params (string Tipo, string Padrao)[] regras)
    {
        var programa = new JsonObject
        {
            ["chave"] = chave,
            ["obrigatorio"] = obrigatorio,
            ["regras"] = new JsonArray(regras.Select(r => (JsonNode?)new JsonObject { ["tipo"] = r.Tipo, ["padrao"] = r.Padrao }).ToArray()),
        };
        if (versao is not null)
        {
            programa["versao"] = versao;
        }

        if (nome is not null)
        {
            programa["nome"] = nome;
        }

        return programa;
    }
}
