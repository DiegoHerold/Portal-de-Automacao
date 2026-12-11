using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Tests;

/// <summary>Agent 0.5.0: as variáveis de ambiente que o Portal entrega (só na memória, só para o processo).</summary>
public sealed class AmbienteDaAutomacaoTests
{
    private const string Rota = $"{PortalHttps.Base}/preparos/ic/1.0.0/ambiente";

    [Fact]
    public async Task Pede_com_a_sessao_e_le_so_o_que_vale()
    {
        var portal = new PortalFalso(HttpStatusCode.OK, new JsonObject
        {
            ["marca"] = new string('c', 64),
            ["variaveis"] = new JsonObject
            {
                ["AMBIENTE"] = "producao",
                ["DOMINIO_DB_PASSWORD"] = "segredo-forte",
                ["Path"] = @"C:\mau",
                ["PYTHONPATH"] = @"C:\mau",
                ["portal_modo"] = "x",
                ["1ERRADO"] = "x",
                ["NUMERO"] = 3,
                ["GRANDE"] = new string('x', AmbienteDaAutomacao.MaximoDoValor + 1),
            },
            ["faltando"] = new JsonArray("EMAIL_ADMIN", "nome inválido"),
            ["sensiveis"] = new JsonArray("DOMINIO_DB_PASSWORD"),
        });
        using var https = new PortalHttps(new Uri("https://portal.teste"), portal);

        ValoresDoAmbiente valores = await AmbienteDaAutomacao.PedirAsync(https, "tok", "ic", "1.0.0", "execucao", "att_1", CancellationToken.None);

        Assert.Equal(new Dictionary<string, string> { ["AMBIENTE"] = "producao", ["DOMINIO_DB_PASSWORD"] = "segredo-forte" }, valores.Variaveis);
        Assert.Equal(["EMAIL_ADMIN"], valores.Faltando);
        Assert.Equal(["segredo-forte"], valores.ParaMascarar);
        Assert.Equal(Rota, portal.Rota);
        Assert.Equal("Bearer tok", portal.Autorizacao);
        Assert.Equal("""{"para":"execucao","tentativa":"att_1"}""", portal.Corpo);
    }

    [Theory]
    [InlineData(HttpStatusCode.NotFound, "HTTP 404")]
    [InlineData(HttpStatusCode.Forbidden, "HTTP 403")]
    public async Task Recusa_do_portal_vira_falha_com_o_motivo(HttpStatusCode status, string esperado)
    {
        var portal = new PortalFalso(status, new JsonObject { ["erro"] = "versão indisponível para esta máquina" });
        using var https = new PortalHttps(new Uri("https://portal.teste"), portal);

        FalhaDoAmbiente falha = await Assert.ThrowsAsync<FalhaDoAmbiente>(() =>
            AmbienteDaAutomacao.PedirAsync(https, "tok", "ic", "1.0.0", "teste", null, CancellationToken.None));

        Assert.Equal(FalhaDoAmbiente.Indisponivel, falha.Codigo);
        Assert.Contains(esperado, falha.Detalhe);
        Assert.Contains("versão indisponível", falha.Detalhe);
        Assert.Equal("""{"para":"teste"}""", portal.Corpo);
    }

    [Fact]
    public void Item_do_estado_desejado_diz_se_pede_o_que_falta_e_a_marca()
    {
        var item = new JsonObject
        {
            ["ambiente"] = new JsonObject
            {
                ["marca"] = new string('d', 64),
                ["variaveis"] = new JsonArray(new JsonObject { ["nome"] = "A", ["segredo"] = "s", ["campo"] = "a", ["obrigatorio"] = true }),
                ["faltando"] = new JsonArray("dominio", "dominio", ""),
            },
        };
        Assert.True(AmbienteDaAutomacao.Pede(item));
        Assert.False(AmbienteDaAutomacao.Pede(new JsonObject()));
        Assert.False(AmbienteDaAutomacao.Pede(new JsonObject { ["ambiente"] = new JsonObject { ["variaveis"] = new JsonArray() } }));
        Assert.Equal(["dominio"], AmbienteDaAutomacao.SegredosFaltando(item));

        string config = new('e', 64);
        Assert.Equal(config, AmbienteDaAutomacao.Marca(config, new JsonObject())); // sem ambiente: a marca de antes (nada retesta)
        string comAmbiente = AmbienteDaAutomacao.Marca(config, item);
        Assert.NotEqual(config, comAmbiente);
        item["ambiente"]!["marca"] = new string('f', 64);
        Assert.NotEqual(comAmbiente, AmbienteDaAutomacao.Marca(config, item));
        item["ambiente"]!["marca"] = "nao-hex";
        Assert.Equal(config, AmbienteDaAutomacao.Marca(config, item));
    }

    [Theory]
    [InlineData("EMAIL_ADMIN", true)]
    [InlineData("_INTERNA", true)]
    [InlineData("PATH", false)]
    [InlineData("SystemRoot", false)]
    [InlineData("PORTAL_PASTA_DE_DADOS", false)]
    [InlineData("AUTOMATION_EVENTS_PIPE", false)]
    [InlineData("PYTHONHOME", false)]
    [InlineData("TEM ESPACO", false)]
    public void Nome_reservado_ou_fora_do_formato_nao_entra(string nome, bool aceito) =>
        Assert.Equal(aceito, AmbienteDaAutomacao.NomeAceito(nome));

    private sealed class PortalFalso(HttpStatusCode status, JsonObject resposta) : HttpMessageHandler
    {
        public string? Rota { get; private set; }

        public string? Autorizacao { get; private set; }

        public string? Corpo { get; private set; }

        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage pedido, CancellationToken cancelamento)
        {
            Rota = pedido.RequestUri!.AbsolutePath;
            Autorizacao = pedido.Headers.Authorization?.ToString();
            Corpo = pedido.Content is null ? null : await pedido.Content.ReadAsStringAsync(cancelamento);
            var conteudo = new ByteArrayContent(Encoding.UTF8.GetBytes(resposta.ToJsonString()));
            conteudo.Headers.ContentType = new MediaTypeHeaderValue("application/json");
            return new HttpResponseMessage(status) { Content = conteudo };
        }
    }
}
