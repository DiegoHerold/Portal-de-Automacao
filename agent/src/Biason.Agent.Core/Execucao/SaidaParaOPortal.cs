using System.Text.Json.Nodes;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Execucao;

/// <summary>A resposta de erro do Portal a uma mensagem (<c>portal.error</c> com a correlação).</summary>
public sealed class RecusaDaMensagem(string codigo, string detalhe) : Exception($"{codigo}: {detalhe}")
{
    public string Codigo { get; } = codigo;
}

/// <summary>
/// O que as execuções usam do núcleo para falar com o Portal. Vale entre conexões: a fila é em disco, e uma queda no meio
/// da execução não perde mensagem (o Portal recebe de novo com o mesmo <c>message_id</c> e não duplica).
/// </summary>
public interface ISaidaParaOPortal
{
    /// <summary>Põe na fila de saída (em disco) e devolve o <c>message_id</c>.</summary>
    string Enfileirar(string tipo, JsonObject payload);

    /// <summary>O <c>payload</c> do <c>portal.ack</c> daquela mensagem; <see cref="RecusaDaMensagem"/> se o Portal recusou.</summary>
    Task<JsonObject> EsperarAckAsync(string messageId, TimeSpan prazo, CancellationToken cancelamento);

    /// <summary>As rotas HTTPS (entrada, pacote, upload), com a sessão vigente.</summary>
    PortalHttps Https { get; }

    /// <summary>A sessão vigente; <c>null</c> sem conexão.</summary>
    string? Sessao { get; }

    DateTimeOffset AgoraNoPortal();
}
