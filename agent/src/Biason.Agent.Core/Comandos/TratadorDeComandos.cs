using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Dados;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Versoes;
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
/// Oferta, commit e cancelar vão para o <see cref="GerenteDeExecucoes"/> (Fase 5), que aceita ou recusa pela capacidade da
/// máquina. Sem gerente (sem host de sessão configurado), a oferta é recusada com <c>CAPABILITY_UNAVAILABLE</c>, ou com
/// <c>AGENT_UPDATING</c> enquanto troca de versão; recusar não é falha da automação (o job volta para a fila).
/// O estado desejado (Fase 4) vai para o <see cref="Atualizador"/>. As ações e o diagnóstico chegam nas próximas
/// fases; até lá, <c>UNKNOWN_ACTION</c> (também o <c>agent.update.request</c> provisório, que o estado desejado substituiu).
/// </remarks>
public sealed class TratadorDeComandos
{
    public const string MotivoDaRecusaDaOferta = "o Agent desta máquina ainda não executa automações";

    public const string MotivoDaRecusaAtualizando = "o Agent desta máquina está trocando de versão";

    private static readonly HashSet<string> SoRecebe = new(StringComparer.Ordinal)
    {
        // Chega, é confirmado e fica para as próximas fases: nada a aplicar nesta versão.
        "agent.configuration.update",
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
    private readonly Atualizador? _atualizador;
    private readonly GerenteDeExecucoes? _execucoes;
    private readonly Action? _pedirInventario;
    private readonly DadosDasAutomacoes? _dados;

    /// <param name="pedirInventario">
    /// Fase 3: o <c>agent.capabilities.request</c> também pede o inventário (<c>agent.profile.updated</c>), que o núcleo
    /// monta fora do tratamento do comando e põe na fila.
    /// </param>
    public TratadorDeComandos(
        FilaLocal fila,
        Func<DateTimeOffset> agoraNoPortal,
        Func<JsonObject> capacidades,
        Atualizador? atualizador = null,
        GerenteDeExecucoes? execucoes = null,
        Action? pedirInventario = null,
        DadosDasAutomacoes? dados = null)
    {
        _fila = fila;
        _agoraNoPortal = agoraNoPortal;
        _capacidades = capacidades;
        _atualizador = atualizador;
        _execucoes = execucoes;
        _pedirInventario = pedirInventario;
        _dados = dados;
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

        if (tipo == "execution.offer" && _execucoes is not null)
        {
            if (_execucoes.Ofertar(payload) is not { } resposta)
            {
                return Recusado("INVALID", "oferta sem os ids");
            }

            paraAFila.Add(resposta);
            return Recebido();
        }

        if (tipo == "execution.commit")
        {
            // Sem gerente (versão sem host de sessão) a oferta já foi recusada: o commit não chega a valer.
            return _execucoes is null || _execucoes.Commit(payload) ? Recebido() : Recusado("INVALID", "commit de uma oferta que esta máquina não aceitou");
        }

        if (tipo == "execution.cancel")
        {
            // Tentativa que esta máquina não tem (já acabou): confirmado, nada a fazer.
            _execucoes?.Cancelar(payload);
            return Recebido();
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

        if (tipo == "agent.desired_state")
        {
            // Fase 4: guardado aqui; a atualização roda fora do tratamento do comando e conta o andamento.
            return _atualizador is not null && _atualizador.Receber(payload) is null
                ? Recusado("INVALID", "estado desejado fora do formato")
                : Recebido();
        }

        if (tipo == "agent.dados.pedido")
        {
            // Agent 0.5.0 (contracts/dados/v1): confirmado aqui; o passo roda fora do tratamento do comando e conta o
            // andamento (agent.dados.andamento) pela fila de saída.
            if (_dados is null)
            {
                return Recusado("UNKNOWN_ACTION", "esta versão do Agent ainda não faz isso");
            }

            return _dados.Receber(payload)
                ? Recebido()
                : Recusado("INVALID", "pedido de dados sem operacao_id, passo, acao, chave ou conjunto no formato");
        }

        if (tipo == "agent.capabilities.request")
        {
            paraAFila.Add(("agent.capabilities.updated", _capacidades()));
            _pedirInventario?.Invoke();
            return Recebido();
        }

        return SoRecebe.Contains(tipo) ? Recebido() : Recusado("INVALID", "comando sem tratamento");
    }

    private JsonObject? RecusaDaOferta(JsonObject? oferta)
    {
        bool atualizando = _atualizador?.Atualizando == true;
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
            ["rejection_code"] = atualizando ? "AGENT_UPDATING" : "CAPABILITY_UNAVAILABLE",
            ["rejection_details"] = new JsonObject { ["motivo"] = atualizando ? MotivoDaRecusaAtualizando : MotivoDaRecusaDaOferta },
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
