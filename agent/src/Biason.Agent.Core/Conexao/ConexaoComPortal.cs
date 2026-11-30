using System.Net;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Conexao;

/// <summary>O WebSocket não abriu: 401 (sessão inválida ou vencida), 503 (Portal indisponível) ou falha de rede.</summary>
public sealed class ConexaoRecusada : Exception
{
    public ConexaoRecusada(HttpStatusCode status, Exception? causa)
        : base($"WebSocket recusado: HTTP {(int)status}", causa)
    {
        Status = status;
    }

    public HttpStatusCode Status { get; }
}

/// <summary>
/// O WebSocket com o Portal (<c>wss</c>, a CA fixada, sem proxy e sem compressão). Um envio por vez; a leitura monta a
/// mensagem inteira e recusa o que passar do quadro máximo.
/// </summary>
public sealed class ConexaoComPortal : IAsyncDisposable
{
    private readonly ClientWebSocket _ws;
    private readonly SemaphoreSlim _envio = new(1, 1);

    private ConexaoComPortal(ClientWebSocket ws)
    {
        _ws = ws;
    }

    public int? CodigoDeFechamento => _ws.CloseStatus is { } status ? (int)status : null;

    public string? MotivoDoFechamento => _ws.CloseStatusDescription;

    public bool Aberta => _ws.State == WebSocketState.Open;

    public static async Task<ConexaoComPortal> AbrirAsync(
        PortalHttps portal,
        string token,
        string agenteHttp,
        CancellationToken cancelamento)
    {
        var ws = new ClientWebSocket();
        ws.Options.SetRequestHeader("Authorization", $"Bearer {token}");
        ws.Options.SetRequestHeader("User-Agent", agenteHttp);
        ws.Options.CollectHttpResponseDetails = true;
        ws.Options.KeepAliveInterval = TimeSpan.FromSeconds(20);
        ws.Options.DangerousDeflateOptions = null;
        using var limite = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
        limite.CancelAfter(Protocolo.Protocolo.EsperaDoHandshake);
        try
        {
            using var invocador = new HttpMessageInvoker(portal.Handler, disposeHandler: false);
            await ws.ConnectAsync(portal.UrlDoWebSocket, invocador, limite.Token);
            return new ConexaoComPortal(ws);
        }
        catch (Exception ex) when (ex is WebSocketException or HttpRequestException or OperationCanceledException
                                   && !cancelamento.IsCancellationRequested)
        {
            HttpStatusCode status = ws.HttpStatusCode;
            ws.Dispose();
            throw new ConexaoRecusada(status, ex);
        }
    }

    public async Task EnviarAsync(JsonObject envelope, CancellationToken cancelamento)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(envelope.ToJsonString());
        await _envio.WaitAsync(cancelamento);
        try
        {
            await _ws.SendAsync(bytes, WebSocketMessageType.Text, endOfMessage: true, cancelamento);
        }
        finally
        {
            _envio.Release();
        }
    }

    /// <summary>A próxima mensagem de texto, ou <c>null</c> quando a conexão fechou.</summary>
    public async Task<string?> ReceberAsync(CancellationToken cancelamento)
    {
        byte[] pedaco = new byte[16 * 1024];
        using var mensagem = new MemoryStream();
        while (true)
        {
            WebSocketReceiveResult resultado;
            try
            {
                resultado = await _ws.ReceiveAsync(pedaco, cancelamento);
            }
            catch (WebSocketException)
            {
                return null;
            }

            if (resultado.MessageType == WebSocketMessageType.Close)
            {
                return null;
            }

            mensagem.Write(pedaco, 0, resultado.Count);
            if (mensagem.Length > Protocolo.Protocolo.MaximoDoQuadro)
            {
                await FecharAsync(Protocolo.CodigosDeFechamento.QuadroGrande, "quadro grande demais", CancellationToken.None);
                return null;
            }

            if (!resultado.EndOfMessage)
            {
                continue;
            }

            if (resultado.MessageType == WebSocketMessageType.Binary)
            {
                // O protocolo só usa texto: o quadro binário é ignorado (e registrado por quem chama).
                return "";
            }

            return Encoding.UTF8.GetString(mensagem.GetBuffer(), 0, (int)mensagem.Length);
        }
    }

    public async Task FecharAsync(int codigo, string motivo, CancellationToken cancelamento)
    {
        if (_ws.State is not (WebSocketState.Open or WebSocketState.CloseReceived))
        {
            return;
        }

        try
        {
            using var limite = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
            limite.CancelAfter(TimeSpan.FromSeconds(5));
            await _ws.CloseAsync((WebSocketCloseStatus)codigo, motivo, limite.Token);
        }
        catch (Exception ex) when (ex is WebSocketException or OperationCanceledException)
        {
            _ws.Abort();
        }
    }

    public async ValueTask DisposeAsync()
    {
        await FecharAsync(Protocolo.CodigosDeFechamento.Normal, "", CancellationToken.None);
        _ws.Dispose();
        _envio.Dispose();
    }
}
