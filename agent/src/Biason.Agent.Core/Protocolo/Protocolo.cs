using System.Text.Json.Nodes;

namespace Biason.Agent.Core.Protocolo;

/// <summary>
/// Protocolo Portal-Agent 1.0 (<c>contracts/protocol/v1</c> e <c>contracts/messages</c>). Os números e listas daqui são
/// conferidos contra os arquivos de <c>contracts/</c> nos testes, para os dois lados nunca divergirem.
/// </summary>
public static class Protocolo
{
    public const string Versao = "1.0";

    /// <summary><c>websocket.max_frame_bytes</c>: quadro maior que isto o Portal fecha com 1009, e o Agent também.</summary>
    public const int MaximoDoQuadro = 1_048_576;

    /// <summary><c>websocket.max_message_bytes</c>: o padrão por mensagem.</summary>
    public const int MaximoDaMensagem = 65_536;

    /// <summary><c>websocket.handshake_timeout_seconds</c>.</summary>
    public static readonly TimeSpan EsperaDoHandshake = TimeSpan.FromSeconds(15);

    /// <summary><c>websocket.max_message_bytes_by_type</c>.</summary>
    public static readonly IReadOnlyDictionary<string, int> MaximoPorTipo = new Dictionary<string, int>(StringComparer.Ordinal)
    {
        ["agent.connect"] = 16_384,
        ["agent.heartbeat"] = 24_576,
        ["agent.sync_state"] = 262_144,
        ["agent.profile.updated"] = 262_144,
        ["agent.capabilities.updated"] = 65_536,
        ["agent.implantacao.relatorio"] = 262_144,
        ["execution.event.batch"] = 1_000_000,
    };

    /// <summary>As mensagens do Portal da classe <c>comando</c>: todas recebem <c>agent.command.ack</c>.</summary>
    public static readonly IReadOnlySet<string> Comandos = new HashSet<string>(StringComparer.Ordinal)
    {
        "agent.configuration.update",
        "agent.diagnostic.request",
        "agent.capabilities.request",
        "agent.update.request",
        "agent.action.request",
        "agent.desired_state",
        "execution.offer",
        "execution.commit",
        "execution.cancel",
        "agent.dados.pedido",
    };

    /// <summary>As mensagens do Portal da classe <c>controle</c>.</summary>
    public static readonly IReadOnlySet<string> Controles = new HashSet<string>(StringComparer.Ordinal)
    {
        "agent.connected",
        "portal.ack",
        "portal.error",
        "portal.disconnect",
    };

    public static int MaximoDe(string tipo)
    {
        return MaximoPorTipo.TryGetValue(tipo, out int maximo) ? maximo : MaximoDaMensagem;
    }

    public static string NovoMessageId() => $"msg_{Guid.NewGuid():N}";

    /// <summary>Um <c>agent_instance_id</c> por partida do núcleo: as reconexões dele usam o mesmo.</summary>
    public static string NovaInstancia() => $"agi_{Guid.NewGuid():N}";

    public static JsonObject Envelope(
        string tipo,
        JsonNode payload,
        string messageId,
        string sentAt,
        string agentId,
        string agentInstanceId)
    {
        return new JsonObject
        {
            ["protocol_version"] = Versao,
            ["message_id"] = messageId,
            ["message_type"] = tipo,
            ["sent_at"] = sentAt,
            ["agent_id"] = agentId,
            ["agent_instance_id"] = agentInstanceId,
            ["payload"] = payload,
        };
    }

    public static string? Texto(JsonNode? no, string campo)
    {
        return no is JsonObject objeto && objeto[campo] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;
    }
}

/// <summary>Os códigos de fechamento do WebSocket do Agent (<c>contracts/protocol/v1/close-codes.json</c>).</summary>
public static class CodigosDeFechamento
{
    public const int Normal = 1000;
    public const int Binario = 1003;
    public const int Identidade = 1008;
    public const int QuadroGrande = 1009;
    public const int Interno = 1011;
    public const int Substituida = 4000;
    public const int RevogadoOuQuarentena = 4001;
    public const int ProtocoloIncompativel = 4003;
    public const int ErrosDemais = 4008;
    public const int SessaoVencida = 4010;
}
