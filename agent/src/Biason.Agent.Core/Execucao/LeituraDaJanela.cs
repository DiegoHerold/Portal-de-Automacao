using System.Net;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Execucao;

internal sealed class LeituraDaJanela(
    FilaLocal fila,
    Func<string, string, JsonObject, CancellationToken, Task<RespostaDoPortal>> validarNoPortal,
    TimeProvider relogio,
    Func<string?> agentId,
    Func<string, string, string, string>? pararLocal = null,
    string? pastaDasAutomacoes = null)
{
    private const int Limite = 100;
    private static readonly TimeSpan Validade = TimeSpan.FromMinutes(15);
    private readonly Lock _trava = new();
    private readonly Dictionary<string, Observacao> _tentativas = new(StringComparer.Ordinal);
    private readonly Dictionary<string, Acesso> _acessos = new(StringComparer.Ordinal);
    private readonly Dictionary<string, long> _consultas = new(StringComparer.Ordinal);
    private long _ordem;
    private long _consulta;

    public void Observar(string tipo, JsonObject dados)
    {
        string? id = P.Texto(dados, "execution_attempt_id");
        if (id is null)
        {
            return;
        }
        if (tipo is not ("execution.started" or "execution.completed" or "execution.cancelled" or "execution.failed"
            or "execution.timed_out" or "execution.lost" or "execution.event.batch"))
        {
            return;
        }

        lock (_trava)
        {
            switch (tipo)
            {
                case "execution.started":
                    _tentativas[id] = new Observacao(id, ++_ordem, relogio.GetUtcNow());
                    break;
                case "execution.completed":
                case "execution.cancelled":
                case "execution.failed":
                case "execution.timed_out":
                case "execution.lost":
                    if (!_tentativas.TryGetValue(id, out Observacao? tentativa))
                    {
                        tentativa = new Observacao(id, ++_ordem, relogio.GetUtcNow());
                        _tentativas[id] = tentativa;
                    }
                    tentativa.Fim = relogio.GetUtcNow();
                    tentativa.PedidoDeParada = P.Texto(dados["parada_local"], "id");
                    // O motivo que foi ao Portal (já mascarado): a janela mostra o que deu errado sem abrir o Portal.
                    tentativa.Erro = P.Texto(dados["error"], "message") is { } erro && erro.Length > 0
                        ? (erro.Length > 500 ? erro[..500] : erro) : null;
                    tentativa.Estado = tipo switch
                    {
                        "execution.completed" => "concluida",
                        "execution.cancelled" => "cancelada",
                        "execution.timed_out" => "tempo_esgotado",
                        "execution.lost" => "perdida",
                        _ => "falha",
                    };
                    break;
                case "execution.event.batch" when _tentativas.TryGetValue(id, out Observacao? ativa) && ativa.Fim is null:
                    if (dados["events"] is JsonArray eventos)
                    {
                        foreach (JsonNode? envelope in eventos)
                        {
                            ativa.Receber(envelope?["payload"]);
                        }
                    }
                    break;
            }
            foreach (Observacao antiga in _tentativas.Values.Where(t => t.Fim is not null)
                .OrderByDescending(t => t.Ordem).Skip(Limite - 5).ToArray())
            {
                _tentativas.Remove(antiga.Id);
            }
        }
    }

    public void ReconciliarParada(JsonNode? ack)
    {
        if (P.Texto(ack, "tentativa") is not { } id || P.Texto(ack, "pedido") is not { } pedido)
        {
            return;
        }
        lock (_trava)
        {
            if (_tentativas.TryGetValue(id, out Observacao? tentativa) && tentativa.PedidoDeParada == pedido)
            {
                tentativa.EstadoOficial = P.Texto(ack, "estado_oficial");
            }
        }
    }

    /// <summary>O "Pedir cadastro de novo" da janela (revogado ou recusado): "pedido" ou "indisponivel".</summary>
    public Func<string>? PedirCadastroDeNovo { get; init; }

    public async Task<JsonObject> ConsultarAsync(string sid, JsonObject pedido, CancellationToken cancelamento)
    {
        if (P.Texto(pedido, "acao") == "catalogo")
        {
            return Catalogo();
        }
        if (P.Texto(pedido, "acao") == "recadastrar")
        {
            // Sem acesso do Portal: revogado ou recusado não tem sessão. Só sai um pedido pendente, que alguém com
            // permissão aprova em Maquinas conferindo o codigo novo.
            return Estado(PedirCadastroDeNovo?.Invoke() ?? "indisponivel");
        }
        if (P.Texto(pedido, "acao") == "esquecer")
        {
            lock (_trava)
            {
                _acessos.Remove(sid);
                _consultas.Remove(sid);
            }
            return Estado("sem_acesso");
        }
        if (P.Texto(pedido, "acao") == "autorizar")
        {
            return await AutorizarAsync(sid, P.Texto(pedido, "token"), cancelamento);
        }

        lock (_trava)
        {
            string? idDoAgent = agentId();
            if (!_acessos.TryGetValue(sid, out Acesso? acesso) || acesso.AgentId != idDoAgent)
            {
                return Estado("sem_acesso");
            }
            if (relogio.GetElapsedTime(acesso.ConcedidaEm) >= Validade)
            {
                return Estado("expirado");
            }
            if (P.Texto(pedido, "acao") == "parar")
            {
                string id = P.Texto(pedido, "tentativa") ?? "";
                if (acesso.Tentativas.GetValueOrDefault(id) is not { Controlar: true, Operador: { } operador })
                {
                    return Estado("sem_acesso");
                }
                if (!_tentativas.TryGetValue(id, out Observacao? tentativa) || tentativa.Fim is not null)
                {
                    return Estado("encerrada");
                }
                string resultado = pararLocal?.Invoke(id, sid, operador) ?? "indisponivel";
                if (resultado == "parando")
                {
                    tentativa.Estado = resultado;
                }
                return Estado(resultado);
            }
            if (P.Texto(pedido, "acao") == "logs")
            {
                string id = P.Texto(pedido, "tentativa") ?? "";
                return acesso.Tentativas.GetValueOrDefault(id)?.Logs == true && _tentativas.ContainsKey(id)
                    ? new JsonObject { ["estado"] = "ok", ["logs"] = fila.LerLogsDaJanela(id, Cursor(pedido)) }
                    : Estado("sem_acesso");
            }
            if (P.Texto(pedido, "acao") != "listar")
            {
                return Estado("indisponivel");
            }

            var antes = Cursor(pedido);
            var linhas = _tentativas.Values.Where(t => acesso.Tentativas.ContainsKey(t.Id)).ToArray();
            var ativas = linhas.Where(t => t.Fim is null).OrderByDescending(t => t.Ordem).Select(t => Linha(t, acesso));
            const int pagina = 10;
            var historico = linhas.Where(t => t.Fim is not null && (antes is null || t.Ordem < antes))
                .OrderByDescending(t => t.Ordem).Take(pagina + 1).ToArray();
            return new JsonObject
            {
                ["estado"] = "ok",
                ["ativas"] = new JsonArray(ativas.ToArray()),
                ["historico"] = new JsonArray(historico.Take(pagina).Select(t => Linha(t, acesso)).ToArray()),
                ["antes"] = historico.Length > pagina ? JsonValue.Create(historico[pagina - 1].Ordem) : null,
            };
        }
    }

    private JsonObject Catalogo()
    {
        var pacotes = new JsonArray();
        if (pastaDasAutomacoes is not null && Directory.Exists(pastaDasAutomacoes))
        {
            try
            {
                foreach (string pasta in Directory.EnumerateDirectories(pastaDasAutomacoes)
                    .SelectMany(Directory.EnumerateDirectories).Where(p => Directory.Exists(Path.Combine(p, "pacote")))
                    .OrderBy(p => p, StringComparer.OrdinalIgnoreCase).Take(100))
                {
                    string versao = Path.GetFileName(pasta);
                    if (!versao.StartsWith('.'))
                    {
                        pacotes.Add(new JsonObject
                        {
                            ["chave"] = Path.GetFileName(Path.GetDirectoryName(pasta)),
                            ["versao"] = versao,
                        });
                    }
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                return Estado("indisponivel");
            }
        }
        return new JsonObject { ["estado"] = "ok", ["pacotes"] = pacotes };
    }

    private JsonObject Linha(Observacao t, Acesso acesso) => new()
    {
        ["id"] = t.Id,
        ["nome"] = acesso.Tentativas[t.Id].Nome,
        ["estado"] = t.Estado,
        // Encerrada com erro: a etapa onde parou (a primeira que terminou com erro), não "nenhuma".
        ["etapa"] = t.Etapa ?? (t.Fim is not null ? t.EtapaComErro : null),
        ["item"] = t.Item,
        ["erro"] = t.Erro,
        ["progresso"] = t.Progresso,
        ["inicio"] = Tempo.Formatar(t.Inicio),
        ["fim"] = t.Fim is { } fim ? Tempo.Formatar(fim) : null,
        ["pendente"] = fila.TemPendenciaDaJanela(t.Id),
        ["podeVerLogs"] = acesso.Tentativas[t.Id].Logs,
        ["podeParar"] = t.Fim is null && acesso.Tentativas[t.Id].Controlar,
        ["estadoOficial"] = t.EstadoOficial,
    };

    private async Task<JsonObject> AutorizarAsync(string sid, string? token, CancellationToken cancelamento)
    {
        string? id = agentId();
        if (id is null || string.IsNullOrEmpty(token) || token.Length > 8192 || token.Any(char.IsWhiteSpace))
        {
            return Estado("sem_acesso");
        }
        string[] ids;
        long consulta;
        lock (_trava)
        {
            consulta = _consultas[sid] = ++_consulta;
            ids = _tentativas.Values.OrderByDescending(t => t.Fim is null)
                .ThenByDescending(t => t.Ordem).Take(Limite).Select(t => t.Id).ToArray();
        }
        long solicitadaEm = relogio.GetTimestamp();
        RespostaDoPortal resposta;
        try
        {
            using var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
            prazo.CancelAfter(TimeSpan.FromSeconds(4));
            resposta = await validarNoPortal($"/api/v1/janela/{Uri.EscapeDataString(id)}/leitura-local",
                token, new JsonObject { ["tentativas"] = new JsonArray(ids.Select(x => (JsonNode?)JsonValue.Create(x)).ToArray()) }, prazo.Token);
        }
        catch (Exception ex) when (ex is PortalInalcancavel || ex is OperationCanceledException && !cancelamento.IsCancellationRequested)
        {
            return Estado("indisponivel");
        }
        lock (_trava)
        {
            if (_consultas.GetValueOrDefault(sid) != consulta)
            {
                return Estado("indisponivel");
            }
            if (resposta.Status is HttpStatusCode.Unauthorized or HttpStatusCode.Forbidden)
            {
                _acessos.Remove(sid);
                return Estado("sem_acesso");
            }
            if (resposta.Status != HttpStatusCode.OK || resposta.Corpo is null || id != agentId())
            {
                return Estado("indisponivel");
            }
            var autorizadas = new Dictionary<string, Permissao>(StringComparer.Ordinal);
            foreach (string tentativa in ids)
            {
                if (resposta.Corpo[tentativa] is JsonObject autorizada && P.Texto(autorizada, "nome") is { } nome)
                {
                    autorizadas[tentativa] = new Permissao(nome,
                        autorizada["logs"] is JsonValue valor && valor.TryGetValue(out bool logs) && logs,
                        autorizada["controlar"] is JsonValue controle && controle.TryGetValue(out bool controla) && controla,
                        P.Texto(autorizada, "operador"));
                }
            }
            _acessos[sid] = new Acesso(id, solicitadaEm, autorizadas);
            return Estado("ok");
        }
    }

    private static JsonObject Estado(string estado) => new() { ["estado"] = estado };

    private static long? Cursor(JsonObject pedido) =>
        pedido["antes"] is JsonValue valor && valor.TryGetValue(out long cursor) && cursor > 0 ? cursor : null;

    private sealed record Acesso(string AgentId, long ConcedidaEm, Dictionary<string, Permissao> Tentativas);
    private sealed record Permissao(string Nome, bool Logs, bool Controlar, string? Operador);

    private sealed class Observacao(string id, long ordem, DateTimeOffset inicio)
    {
        public string Id { get; } = id;
        public long Ordem { get; } = ordem;
        public DateTimeOffset Inicio { get; } = inicio;
        public DateTimeOffset? Fim { get; set; }
        public string Estado { get; set; } = "rodando";
        public string? PedidoDeParada { get; set; }
        public string? EstadoOficial { get; set; }
        public string? Erro { get; set; }
        public string? Etapa { get; private set; }
        public string? EtapaComErro { get; private set; }
        public string? Item { get; private set; }
        public int? Progresso { get; private set; }

        public void Receber(JsonNode? evento)
        {
            if (evento is not JsonObject mensagem || mensagem["payload"] is not JsonObject dados)
            {
                return;
            }
            switch (P.Texto(mensagem, "type"))
            {
                case "item.iniciado":
                    Item = P.Texto(dados, "item");
                    Etapa = null;
                    Progresso = null;
                    break;
                case "item.concluido" when Item == P.Texto(dados, "item"):
                    Item = null;
                    Etapa = null;
                    break;
                case "etapa.iniciada":
                    Etapa = P.Texto(dados, "etapa");
                    break;
                case "etapa.concluida" when Etapa == P.Texto(dados, "etapa"):
                    if (P.Texto(dados, "situacao") is "erro" or "interrompida")
                    {
                        EtapaComErro ??= Etapa;
                    }
                    Etapa = null;
                    break;
                case "progresso" when dados["atual"] is JsonValue a && a.TryGetValue(out int atual)
                    && dados["total"] is JsonValue b && b.TryGetValue(out int total) && total > 0:
                    Progresso = (int)Math.Clamp(atual * 100L / total, 0, 100);
                    break;
            }
        }
    }
}
