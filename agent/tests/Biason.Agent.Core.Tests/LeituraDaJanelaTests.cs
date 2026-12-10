using System.Net;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Tests;

public sealed class LeituraDaJanelaTests
{
    [Fact]
    public async Task CatalogoMostraPacotesLocaisSemConsultarOPortal()
    {
        using var pasta = new PastaTemporaria();
        using var fila = new FilaLocal(pasta.Caminho, TimeProvider.System);
        string automacoes = Path.Combine(pasta.Caminho, "automacoes");
        Directory.CreateDirectory(Path.Combine(automacoes, "relatorio", "1.0.0", "pacote"));
        Directory.CreateDirectory(Path.Combine(automacoes, "relatorio", ".2.0.0.parcial", "pacote"));
        var leitura = new LeituraDaJanela(fila, (_, _, _, _) => throw new InvalidOperationException("Chamou o Portal."),
            TimeProvider.System, () => null, pastaDasAutomacoes: automacoes);
        JsonObject catalogo = await leitura.ConsultarAsync("S-1-5-21-1",
            new JsonObject { ["acao"] = "catalogo" }, CancellationToken.None);
        JsonNode? pacote = Assert.Single(catalogo["pacotes"]!.AsArray());
        Assert.Equal("relatorio", (string?)pacote!["chave"]);
        Assert.Equal("1.0.0", (string?)pacote["versao"]);
    }

    [Fact]
    public async Task AcessoPorTentativaESidExpiraESoEntregaLogsAindaNaFila()
    {
        using var pasta = new PastaTemporaria();
        var relogio = new RelogioDeTeste(DateTimeOffset.UtcNow);
        using var fila = new FilaLocal(pasta.Caminho, relogio);
        var pedidos = new List<(string Id, string Sid, string Operador)>();
        var leitura = new LeituraDaJanela(fila, (_, _, _, _) => Task.FromResult(
            new RespostaDoPortal(HttpStatusCode.OK, JsonNode.Parse("""
                {"permitida":{"nome":"Teste","logs":true,"controlar":true,"operador":"42"},
                 "detalhes":{"nome":"Só detalhes","logs":false,"controlar":false,"operador":"42"}}
                """)!.AsObject())), relogio, () => "agt_teste", (id, sid, operador) =>
                {
                    pedidos.Add((id, sid, operador));
                    return "parando";
                });
        foreach (string id in new[] { "permitida", "detalhes", "outra" })
        {
            leitura.Observar("execution.started", new JsonObject { ["execution_attempt_id"] = id });
        }
        string messageId = fila.Enfileirar("execution.event.batch", JsonNode.Parse("""
            {"execution_attempt_id":"permitida","events":[{"payload":{"type":"log",
              "occurred_at":"2026-12-02T12:00:00Z","payload":{"nivel":"info","texto":"dado já mascarado"}}}]}
            """)!);

        Task<JsonObject> Ler(string acao, string sid = "S-1-5-21-1", string? tentativa = null) =>
            leitura.ConsultarAsync(sid, new JsonObject { ["acao"] = acao, ["token"] = "sessao", ["tentativa"] = tentativa },
                CancellationToken.None);

        Assert.Equal("ok", (await Ler("autorizar"))["estado"]!.GetValue<string>());
        Assert.Equal("sem_acesso", (await Ler("listar", sid: "S-1-5-21-2"))["estado"]!.GetValue<string>());
        JsonArray ativas = (await Ler("listar"))["ativas"]!.AsArray();
        Assert.Equal(2, ativas.Count);
        var tentativaPermitida = ativas.Single(t => (string?)t!["id"] == "permitida");
        Assert.True(tentativaPermitida!["pendente"]!.GetValue<bool>());
        Assert.Equal("sem_acesso", (await Ler("logs", tentativa: "detalhes"))["estado"]!.GetValue<string>());
        Assert.Equal("sem_acesso", (await Ler("parar", tentativa: "detalhes"))["estado"]!.GetValue<string>());
        Assert.Equal("sem_acesso", (await Ler("parar", sid: "S-1-5-21-2", tentativa: "permitida"))["estado"]!.GetValue<string>());
        Assert.Equal("parando", (await Ler("parar", tentativa: "permitida"))["estado"]!.GetValue<string>());
        Assert.Equal("dado já mascarado", (string?)(await Ler("logs", tentativa: "permitida"))["logs"]!["linhas"]![0]!["texto"]);
        fila.Confirmar(messageId);
        Assert.Empty((await Ler("logs", tentativa: "permitida"))["logs"]!["linhas"]!.AsArray());
        relogio.Avancar(TimeSpan.FromMinutes(15));
        Assert.Equal("expirado", (await Ler("listar"))["estado"]!.GetValue<string>());
        Assert.Equal("expirado", (await Ler("logs", tentativa: "permitida"))["estado"]!.GetValue<string>());
        Assert.Equal("expirado", (await Ler("parar", tentativa: "permitida"))["estado"]!.GetValue<string>());
        Assert.Equal(("permitida", "S-1-5-21-1", "42"), Assert.Single(pedidos));
    }

    [Fact]
    public async Task EncerradaComErroMostraAEtapaOndeParouEOMotivo()
    {
        using var pasta = new PastaTemporaria();
        using var fila = new FilaLocal(pasta.Caminho, TimeProvider.System);
        var leitura = new LeituraDaJanela(fila, (_, _, _, _) => Task.FromResult(new RespostaDoPortal(HttpStatusCode.OK,
            JsonNode.Parse("""{"att_1":{"nome":"Integração","logs":true,"controlar":false}}""")!.AsObject())),
            TimeProvider.System, () => "agt_teste");
        leitura.Observar("execution.started", new JsonObject { ["execution_attempt_id"] = "att_1" });
        // Como na Integração Contábil: o login falha em "iniciar" e o aviso por e-mail, no fim, também termina com erro.
        leitura.Observar("execution.event.batch", JsonNode.Parse("""
            {"execution_attempt_id":"att_1","events":[
              {"payload":{"type":"etapa.iniciada","payload":{"etapa":"iniciar"}}},
              {"payload":{"type":"etapa.concluida","payload":{"etapa":"iniciar","situacao":"erro"}}},
              {"payload":{"type":"etapa.iniciada","payload":{"etapa":"aviso"}}},
              {"payload":{"type":"etapa.concluida","payload":{"etapa":"aviso","situacao":"erro"}}}]}
            """)!.AsObject());
        leitura.Observar("execution.failed", new JsonObject
        {
            ["execution_attempt_id"] = "att_1",
            ["error"] = new JsonObject { ["code"] = "AUTOMATION_ERROR", ["message"] = "ErroDominio: sem usuário e senha" },
        });
        JsonObject Pedido(string acao) => new() { ["acao"] = acao, ["token"] = "sessao" };
        Assert.Equal("ok", (await leitura.ConsultarAsync("S-1-5-21-1", Pedido("autorizar"), CancellationToken.None))["estado"]!.GetValue<string>());

        JsonNode? linha = Assert.Single((await leitura.ConsultarAsync("S-1-5-21-1", Pedido("listar"), CancellationToken.None))["historico"]!.AsArray());
        Assert.Equal("falha", (string?)linha!["estado"]);
        Assert.Equal("iniciar", (string?)linha["etapa"]);
        Assert.Equal("ErroDominio: sem usuário e senha", (string?)linha["erro"]);
    }

    [Theory]
    [InlineData("ErroDominio: sem usuário e senha", 1, ": linha 1 | linha 2", "ErroDominio: sem usuário e senha")]
    [InlineData(null, 1, ": Traceback | ValueError: x", "a automação declarou erro: Traceback | ValueError: x")]
    [InlineData(null, 0, "", "a automação declarou erro")]
    public void ErroDeclaradoPeloSdkFicaSoComOResumo(string? resumo, int codigo, string finalDaSaida, string esperado) =>
        Assert.Equal(esperado, Tentativa.ErroDeclarado(resumo, codigo, finalDaSaida));
}
