using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Biason.Agent.Core.Portal;

/// <summary>Resposta de uma rota HTTPS do Agent: o status e o JSON (quando houver e couber no limite).</summary>
public sealed record RespostaDoPortal(HttpStatusCode Status, JsonObject? Corpo);

/// <summary>O Portal não respondeu (rede, TLS, tempo): tentar de novo mais tarde.</summary>
public sealed class PortalInalcancavel : Exception
{
    public PortalInalcancavel(string mensagem, Exception? causa = null)
        : base(mensagem, causa)
    {
    }
}

/// <summary>
/// HTTPS do Agent com o Portal (<c>contracts/enrollment/v1</c>): uma origem só, sem proxy do sistema, sem seguir
/// redirecionamento, com a CA fixada e respostas de tamanho limitado. A sessão (<c>ast_…</c>) vai só no cabeçalho.
/// </summary>
public sealed class PortalHttps : IDisposable
{
    public const string Base = "/api/v1/agent-gateway";

    /// <summary>Resposta JSON maior que isto é recusada (as do cadastro e da sessão têm poucas centenas de bytes).</summary>
    public const int MaximoDaResposta = 64 * 1024;

    private readonly HttpClient _cliente;

    public PortalHttps(Uri portal, ConfiancaTls confianca, string agenteHttp, string? xForwardedFor)
    {
        Origem = new Uri(portal.GetLeftPart(UriPartial.Authority));
        Handler = new SocketsHttpHandler
        {
            UseProxy = false,
            AllowAutoRedirect = false,
            UseCookies = false,
            ConnectTimeout = TimeSpan.FromSeconds(15),
            PooledConnectionLifetime = TimeSpan.FromMinutes(5),
            SslOptions = confianca.Opcoes(),
            MaxResponseHeadersLength = 64,
        };
        _cliente = new HttpClient(Handler, disposeHandler: false)
        {
            BaseAddress = Origem,
            Timeout = TimeSpan.FromSeconds(30),
            MaxResponseContentBufferSize = MaximoDaResposta,
        };
        _cliente.DefaultRequestHeaders.UserAgent.ParseAdd(agenteHttp);
        if (!string.IsNullOrWhiteSpace(xForwardedFor))
        {
            _cliente.DefaultRequestHeaders.Add("X-Forwarded-For", xForwardedFor);
        }
    }

    public Uri Origem { get; }

    /// <summary>O mesmo handler (TLS e sem proxy) serve ao WebSocket.</summary>
    public SocketsHttpHandler Handler { get; }

    public Uri UrlDoWebSocket => new($"wss://{Origem.Authority}{Base}/connect");

    public async Task<RespostaDoPortal> PostarAsync(string rota, JsonObject corpo, CancellationToken cancelamento)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(corpo.ToJsonString());
        using var conteudo = new ByteArrayContent(bytes);
        conteudo.Headers.ContentType = new MediaTypeHeaderValue("application/json");
        using var pedido = new HttpRequestMessage(HttpMethod.Post, Rota(rota)) { Content = conteudo };
        return await EnviarAsync(pedido, cancelamento);
    }

    private Uri Rota(string rota)
    {
        var destino = new Uri(Origem, rota);
        if (destino.GetLeftPart(UriPartial.Authority) != Origem.GetLeftPart(UriPartial.Authority))
        {
            throw new InvalidOperationException("rota de outra origem recusada");
        }

        return destino;
    }

    private async Task<RespostaDoPortal> EnviarAsync(HttpRequestMessage pedido, CancellationToken cancelamento)
    {
        HttpResponseMessage resposta;
        try
        {
            resposta = await _cliente.SendAsync(pedido, cancelamento);
        }
        catch (HttpRequestException ex)
        {
            throw new PortalInalcancavel($"sem resposta do Portal: {ex.HttpRequestError}", ex);
        }
        catch (TaskCanceledException ex) when (!cancelamento.IsCancellationRequested)
        {
            throw new PortalInalcancavel("o Portal não respondeu a tempo", ex);
        }

        using (resposta)
        {
            JsonObject? corpo = null;
            string? tipo = resposta.Content.Headers.ContentType?.MediaType;
            if (tipo == "application/json")
            {
                try
                {
                    byte[] bytes = await resposta.Content.ReadAsByteArrayAsync(cancelamento);
                    corpo = JsonNode.Parse(bytes, documentOptions: new JsonDocumentOptions { MaxDepth = 32 }) as JsonObject;
                }
                catch (JsonException)
                {
                    corpo = null;
                }
                catch (HttpRequestException ex)
                {
                    throw new PortalInalcancavel("resposta do Portal cortada ou grande demais", ex);
                }
            }

            return new RespostaDoPortal(resposta.StatusCode, corpo);
        }
    }

    public void Dispose()
    {
        _cliente.Dispose();
        Handler.Dispose();
    }
}
