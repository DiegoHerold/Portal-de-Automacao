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

    /// <summary>Só nos testes: os pedidos HTTPS vão para <paramref name="paraOsPedidos"/> (um Portal falso, sem rede).</summary>
    internal PortalHttps(Uri portal, HttpMessageHandler paraOsPedidos)
    {
        Origem = new Uri(portal.GetLeftPart(UriPartial.Authority));
        Handler = new SocketsHttpHandler { UseProxy = false, AllowAutoRedirect = false, UseCookies = false };
        _cliente = new HttpClient(paraOsPedidos, disposeHandler: false)
        {
            BaseAddress = Origem,
            Timeout = TimeSpan.FromSeconds(30),
            MaxResponseContentBufferSize = MaximoDaResposta,
        };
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

    /// <summary><c>POST</c> de JSON com a sessão (pedidos da automação feitos pelo núcleo: segredos, e-mail).</summary>
    public async Task<RespostaDoPortal> PostarComSessaoAsync(string rota, string token, JsonObject corpo, CancellationToken cancelamento)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(corpo.ToJsonString());
        using var conteudo = new ByteArrayContent(bytes);
        conteudo.Headers.ContentType = new MediaTypeHeaderValue("application/json");
        using var pedido = new HttpRequestMessage(HttpMethod.Post, Rota(rota)) { Content = conteudo };
        pedido.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        return await EnviarAsync(pedido, cancelamento);
    }

    /// <summary>
    /// <c>GET</c> com a sessão: o corpo inteiro, até <paramref name="limite"/> bytes (mais que isso é recusado sem ler o
    /// resto). <c>null</c> se o Portal respondeu outra coisa que não 200.
    /// </summary>
    public async Task<byte[]?> ObterAsync(string rota, string token, int limite, CancellationToken cancelamento)
    {
        using var memoria = new MemoryStream();
        bool ok = await BaixarAsync(rota, token, memoria, limite, cancelamento);
        return ok ? memoria.ToArray() : null;
    }

    /// <summary>
    /// <c>GET</c> com a sessão, gravando em <paramref name="destino"/> até <paramref name="limite"/> bytes. <c>false</c> se
    /// o Portal respondeu outra coisa que não 200 (o destino fica como estava). Sem redirecionamento: só a origem do Portal.
    /// </summary>
    public async Task<bool> BaixarAsync(string rota, string token, Stream destino, long limite, CancellationToken cancelamento)
    {
        using var pedido = new HttpRequestMessage(HttpMethod.Get, Rota(rota));
        pedido.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        using var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
        prazo.CancelAfter(TimeSpan.FromMinutes(10));
        HttpResponseMessage resposta;
        try
        {
            resposta = await _cliente.SendAsync(pedido, HttpCompletionOption.ResponseHeadersRead, prazo.Token);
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
            if (resposta.StatusCode != HttpStatusCode.OK)
            {
                return false;
            }

            if (resposta.Content.Headers.ContentLength is long declarado && declarado > limite)
            {
                throw new PortalInalcancavel($"resposta de {declarado} bytes, acima do limite de {limite}");
            }

            try
            {
                await using Stream corpo = await resposta.Content.ReadAsStreamAsync(prazo.Token);
                byte[] bloco = new byte[81920];
                long total = 0;
                int lidos;
                while ((lidos = await corpo.ReadAsync(bloco, prazo.Token)) > 0)
                {
                    total += lidos;
                    if (total > limite)
                    {
                        throw new PortalInalcancavel($"resposta acima do limite de {limite} bytes");
                    }

                    await destino.WriteAsync(bloco.AsMemory(0, lidos), prazo.Token);
                }
            }
            catch (Exception ex) when (ex is HttpRequestException or IOException || (ex is OperationCanceledException && !cancelamento.IsCancellationRequested))
            {
                throw new PortalInalcancavel("o download foi cortado", ex);
            }

            return true;
        }
    }

    /// <summary>
    /// <c>GET</c> com a sessão que continua um download cortado (Fase 3): o que já está em <paramref name="destino"/> fica,
    /// e o pedido leva <c>Range: bytes=N-</c>. 206 com <c>Content-Range</c> começando em N (e o total, se vier, igual a
    /// <paramref name="tamanho"/>): acrescenta. 200: o Portal mandou tudo, recomeça do zero. 416 ou 206 que não bate:
    /// recomeça do zero, sem Range. No fim, o arquivo tem no máximo <paramref name="tamanho"/> bytes; quem chama confere
    /// o tamanho, o SHA-256 e a cadeia. <c>false</c> se o Portal respondeu outra coisa (o que já chegou fica, para a
    /// próxima vez). Corte no meio: <see cref="PortalInalcancavel"/>, e o que chegou também fica. Sem redirecionamento:
    /// só a origem do Portal, com a CA fixada.
    /// </summary>
    /// <param name="andamento">Quantos bytes o arquivo já tem, a cada bloco gravado.</param>
    public async Task<bool> BaixarRetomandoAsync(string rota, string token, FileStream destino, long tamanho, Action<long>? andamento,
                                                 CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(destino);
        if (destino.Length > tamanho)
        {
            destino.SetLength(0);
        }

        if (tamanho > 0 && destino.Length == tamanho)
        {
            andamento?.Invoke(tamanho); // já chegou inteiro numa volta anterior (o processo caiu antes de conferir)
            return true;
        }

        for (int vez = 0; vez < 2; vez++)
        {
            long inicio = destino.Length;
            using var pedido = new HttpRequestMessage(HttpMethod.Get, Rota(rota));
            pedido.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
            if (inicio > 0)
            {
                pedido.Headers.Range = new RangeHeaderValue(inicio, null);
            }

            using var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
            prazo.CancelAfter(TimeSpan.FromMinutes(10));
            HttpResponseMessage resposta;
            try
            {
                resposta = await _cliente.SendAsync(pedido, HttpCompletionOption.ResponseHeadersRead, prazo.Token);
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
                if (resposta.StatusCode == HttpStatusCode.OK)
                {
                    inicio = 0;
                    destino.SetLength(0);
                }
                else if (resposta.StatusCode is HttpStatusCode.PartialContent or HttpStatusCode.RequestedRangeNotSatisfiable)
                {
                    if (resposta.StatusCode == HttpStatusCode.RequestedRangeNotSatisfiable || inicio == 0
                        || !FaixaCoerente(resposta.Content.Headers.ContentRange, inicio, tamanho))
                    {
                        destino.SetLength(0);
                        continue; // de novo, do zero e sem Range
                    }
                }
                else
                {
                    return false;
                }

                if (resposta.Content.Headers.ContentLength is long declarado && declarado > tamanho - inicio)
                {
                    throw new PortalInalcancavel($"resposta de {declarado} bytes, acima do que falta ({tamanho - inicio})");
                }

                destino.Seek(inicio, SeekOrigin.Begin);
                long total = inicio;
                try
                {
                    await using Stream corpo = await resposta.Content.ReadAsStreamAsync(prazo.Token);
                    byte[] bloco = new byte[81920];
                    int lidos;
                    while ((lidos = await corpo.ReadAsync(bloco, prazo.Token)) > 0)
                    {
                        if (total + lidos > tamanho)
                        {
                            throw new PortalInalcancavel($"resposta acima do tamanho declarado de {tamanho} bytes");
                        }

                        await destino.WriteAsync(bloco.AsMemory(0, lidos), prazo.Token);
                        total += lidos;
                        andamento?.Invoke(total);
                    }
                }
                catch (Exception ex) when (ex is HttpRequestException or IOException || (ex is OperationCanceledException && !cancelamento.IsCancellationRequested))
                {
                    throw new PortalInalcancavel("o download foi cortado", ex);
                }
                finally
                {
                    await destino.FlushAsync(CancellationToken.None);
                }

                return true;
            }
        }

        return false;
    }

    private static bool FaixaCoerente(ContentRangeHeaderValue? faixa, long inicio, long tamanho) =>
        faixa is { HasRange: true, From: long de }
        && string.Equals(faixa.Unit, "bytes", StringComparison.OrdinalIgnoreCase)
        && de == inicio
        && (faixa.To is null || faixa.To < tamanho)
        && (faixa.Length is null || faixa.Length == tamanho);

    /// <summary><c>PUT</c> de bytes com a sessão (upload de um artefato para a <c>upload_url</c> que o Portal deu). Só a origem do Portal.</summary>
    public async Task<HttpStatusCode> EnviarBytesAsync(string rota, string token, Stream conteudo, string tipo, CancellationToken cancelamento)
    {
        using var corpo = new StreamContent(conteudo);
        corpo.Headers.ContentType = new MediaTypeHeaderValue(tipo);
        using var pedido = new HttpRequestMessage(HttpMethod.Put, Rota(rota)) { Content = corpo };
        pedido.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        RespostaDoPortal resposta = await EnviarAsync(pedido, cancelamento);
        return resposta.Status;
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
