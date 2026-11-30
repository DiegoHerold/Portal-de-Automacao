using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Fila;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Comandos;

/// <summary>O que fazer depois de um comando: o ack (manda na hora) e as mensagens para a fila de saída.</summary>
public sealed record ResultadoDoComando(AckGuardado? Ack, bool Repetido, IReadOnlyList<(string Tipo, JsonObject Payload)> ParaAFila);

/// <summary>
/// Os comandos do Portal (<c>contracts/messages/portal-to-agent</c>, classe <c>comando</c>). Todo comando recebe
/// <c>agent.command.ack</c>: <c>received</c> ao chegar, <c>rejected EXPIRED</c> se já venceu, <c>rejected</c> com o motivo
/// se esta versão não faz aquilo. Comando repetido (mesmo <c>command_id</c>) recebe o mesmo ack e não roda de novo.
/// </summary>
/// <remarks>
/// Nesta versão (Fase 3) o Agent ainda não executa automação: a oferta é recusada com <c>CAPABILITY_UNAVAILABLE</c>,
/// que não é falha da automação (o job volta para a fila). As ações, a atualização e o diagnóstico chegam nas
/// próximas fases; até lá, <c>UNKNOWN_ACTION</c>.
/// </remarks>
public sealed class TratadorDeComandos
{
    public const string MotivoDaRecusaDaOferta = "o Agent desta máquina ainda não executa automações (Fase 3)";

    private static readonly HashSet<string> SoRecebe = new(StringComparer.Ordinal)
    {
        // Chega, é confirmado e fica para as próximas fases: nada a aplicar nesta versão.
        "agent.configuration.update",
        "agent.desired_state",
        "execution.commit",
        "execution.cancel",
    };

    private static readonly HashSet<string> AindaNao = new(StringComparer.Ordinal)
    {
        "agent.action.request",
        "agent.update.request",
        "agent.diagnostic.request",
    };

    private readonly FilaLocal _fila;
    private readonly Func<DateTimeOffset> _agoraNoPortal;
    private readonly Func<JsonObject> _capacidades;

    public TratadorDeComandos(FilaLocal fila, Func<DateTimeOffset> agoraNoPortal, Func<JsonObject> capacidades)
    {
        _fila = fila;
        _agoraNoPortal = agoraNoPortal;
        _capacidades = capacidades;
    }

    public ResultadoDoComando Tratar(JsonObject envelope)
    {
        string tipo = P.Texto(envelope, "message_type") ?? "";
        if (envelope["command"] is not JsonObject bloco
            || P.Texto(bloco, "command_id") is not { } commandId
            || bloco["command_sequence"] is not JsonValue sequenciaNo
            || !sequenciaNo.TryGetValue(out long sequencia))
        {
            // Sem o bloco do comando não há como confirmar: quem chama registra e segue.
            return new ResultadoDoComando(null, false, []);
        }

        AckGuardado? anterior = _fila.AckDoComando(commandId);
        if (anterior is not null)
        {
            return new ResultadoDoComando(anterior, true, []);
        }

        var paraAFila = new List<(string, JsonObject)>();
        JsonObject ack = Decidir(tipo, bloco, envelope["payload"] as JsonObject, paraAFila);
        ack["command_id"] = commandId;
        ack["command_sequence"] = sequencia;
        var guardado = new AckGuardado(P.NovoMessageId(), ack);
        _fila.GuardarAckDoComando(commandId, guardado);
        return new ResultadoDoComando(guardado, false, paraAFila);
    }

    private JsonObject Decidir(string tipo, JsonObject bloco, JsonObject? payload, List<(string, JsonObject)> paraAFila)
    {
        DateTimeOffset? vence = Tempo.Ler(P.Texto(bloco, "expires_at"));
        if (vence is not null && vence <= _agoraNoPortal())
        {
            return Recusado("EXPIRED", "o comando chegou vencido");
        }

        if (!P.Comandos.Contains(tipo))
        {
            return Recusado("INVALID", "tipo de comando desconhecido");
        }

        if (AindaNao.Contains(tipo))
        {
            return Recusado("UNKNOWN_ACTION", "esta versão do Agent ainda não faz isso");
        }

        if (tipo == "execution.offer")
        {
            JsonObject? recusa = RecusaDaOferta(payload);
            if (recusa is null)
            {
                return Recusado("INVALID", "oferta sem os ids");
            }

            paraAFila.Add(("execution.rejected", recusa));
            return Recebido();
        }

        if (tipo == "agent.capabilities.request")
        {
            paraAFila.Add(("agent.capabilities.updated", _capacidades()));
            return Recebido();
        }

        return SoRecebe.Contains(tipo) ? Recebido() : Recusado("INVALID", "comando sem tratamento");
    }

    private JsonObject? RecusaDaOferta(JsonObject? oferta)
    {
        string? ofertaId = P.Texto(oferta, "execution_offer_id");
        string? tentativa = P.Texto(oferta, "execution_attempt_id");
        if (ofertaId is null || tentativa is null)
        {
            return null;
        }

        var recusa = new JsonObject
        {
            ["execution_offer_id"] = ofertaId,
            ["execution_attempt_id"] = tentativa,
            ["rejection_code"] = "CAPABILITY_UNAVAILABLE",
            ["rejection_details"] = new JsonObject { ["motivo"] = MotivoDaRecusaDaOferta },
            ["rejected_at"] = Tempo.Formatar(_agoraNoPortal()),
        };
        if (P.Texto(oferta, "task_execution_id") is { } tarefa)
        {
            recusa["task_execution_id"] = tarefa;
        }

        return recusa;
    }

    private static JsonObject Recebido() => new() { ["status"] = "received" };

    private static JsonObject Recusado(string motivo, string detalhe)
    {
        return new JsonObject { ["status"] = "rejected", ["reason_code"] = motivo, ["detail"] = detalhe };
    }
}
