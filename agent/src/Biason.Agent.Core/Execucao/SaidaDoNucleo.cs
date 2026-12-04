using System.Collections.Concurrent;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// A saída das execuções: a fila em disco do núcleo e a espera do <c>portal.ack</c> de cada mensagem (o resultado do lease
/// e a URL do upload vêm nele). O ack que chega antes de alguém esperar fica guardado um pouco.
/// </summary>
public sealed class SaidaDoNucleo : ISaidaParaOPortal
{
    private static readonly TimeSpan GuardarAckSemEspera = TimeSpan.FromMinutes(2);

    private readonly FilaLocal _fila;
    private readonly Func<DateTimeOffset> _agoraNoPortal;
    private readonly TimeProvider _relogio;
    private readonly ConcurrentDictionary<string, TaskCompletionSource<JsonObject>> _esperas = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, (Resposta Resposta, DateTimeOffset Em)> _chegadas = new(StringComparer.Ordinal);
    private volatile Action? _avisar;
    private volatile Func<string?>? _sessao;

    public SaidaDoNucleo(FilaLocal fila, PortalHttps https, Func<DateTimeOffset> agoraNoPortal, TimeProvider relogio)
    {
        _fila = fila;
        Https = https;
        _agoraNoPortal = agoraNoPortal;
        _relogio = relogio;
    }

    public PortalHttps Https { get; }

    internal LeituraDaJanela? LeituraDaJanela { get; init; }

    public string? Sessao => _sessao?.Invoke();

    public DateTimeOffset AgoraNoPortal() => _agoraNoPortal();

    /// <summary>Uma conexão nova: quem acorda o envio e a sessão vigente.</summary>
    public void Conectar(Action avisar, Func<string?> sessao)
    {
        _avisar = avisar;
        _sessao = sessao;
    }

    public void Desconectar()
    {
        _avisar = null;
        _sessao = null;
    }

    public string Enfileirar(string tipo, JsonObject payload)
    {
        string id = _fila.Enfileirar(tipo, payload);
        LeituraDaJanela?.Observar(tipo, payload);
        _avisar?.Invoke();
        return id;
    }

    public async Task<JsonObject> EsperarAckAsync(string messageId, TimeSpan prazo, CancellationToken cancelamento)
    {
        var espera = new TaskCompletionSource<JsonObject>(TaskCreationOptions.RunContinuationsAsynchronously);
        _esperas[messageId] = espera;
        try
        {
            if (_chegadas.TryRemove(messageId, out (Resposta Resposta, DateTimeOffset Em) chegou))
            {
                Resolver(espera, chegou.Resposta);
            }

            return await espera.Task.WaitAsync(prazo, _relogio, cancelamento);
        }
        finally
        {
            _esperas.TryRemove(messageId, out _);
        }
    }

    /// <summary>O núcleo recebeu o <c>portal.ack</c> desta mensagem.</summary>
    public void Confirmada(string messageId, JsonObject ack)
    {
        LeituraDaJanela?.ReconciliarParada(ack["result"]?["parada_local"]);
        Chegou(messageId, new Resposta(ack, null, null));
    }

    /// <summary>O núcleo recebeu um <c>portal.error</c> com a correlação desta mensagem.</summary>
    public void Recusada(string messageId, string codigo, string detalhe) => Chegou(messageId, new Resposta(null, codigo, detalhe));

    private void Chegou(string messageId, Resposta resposta)
    {
        if (_esperas.TryGetValue(messageId, out TaskCompletionSource<JsonObject>? espera))
        {
            Resolver(espera, resposta);
            return;
        }

        DateTimeOffset agora = _relogio.GetUtcNow();
        foreach ((string id, (Resposta _, DateTimeOffset em)) in _chegadas)
        {
            if (agora - em > GuardarAckSemEspera)
            {
                _chegadas.TryRemove(id, out _);
            }
        }

        _chegadas[messageId] = (resposta, agora);
    }

    private static void Resolver(TaskCompletionSource<JsonObject> espera, Resposta resposta)
    {
        if (resposta.Ack is not null)
        {
            espera.TrySetResult(resposta.Ack);
        }
        else
        {
            espera.TrySetException(new RecusaDaMensagem(resposta.Codigo ?? "RECUSADA", resposta.Detalhe ?? "o Portal recusou a mensagem"));
        }
    }

    private sealed record Resposta(JsonObject? Ack, string? Codigo, string? Detalhe);
}
