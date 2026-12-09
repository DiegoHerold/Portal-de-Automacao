using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Portal;
using Biason.Agent.Core.Requisitos;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Versoes;

/// <summary>
/// Prepara as versões atribuídas (ADR-045). Somente o commit de uma tentativa pode lançar a automação.
/// <para>
/// Fase 3 (ADR-058): a versão que traz <c>requisitos</c> no estado desejado é conferida antes de preparar
/// (<see cref="ConferenciaDosRequisitos"/>); faltando algo obrigatório, o item fica <c>nao_atende</c>, com os motivos, e
/// não é preparado (a próxima volta confere de novo: alguém pode ter instalado o que faltava). Sem <c>requisitos</c>, prepara
/// como antes. Cada item conta o andamento ao Portal a cada mudança: <c>verificando</c>, <c>baixando</c> (com o progresso,
/// no máximo uma vez a cada 10 s por item), <c>preparando</c>, <c>ok</c>, <c>falhou</c> (com o código) e <c>nao_atende</c>.
/// Download cortado: <c>falhou</c> com <c>PACKAGE_UNAVAILABLE</c>, e a próxima volta continua de onde parou.
/// </para>
/// </summary>
public sealed class PreparoAntecipado
{
    /// <summary>Entre dois andamentos só de progresso do mesmo item (a mudança de estado sai sempre).</summary>
    public static readonly TimeSpan IntervaloDoProgresso = TimeSpan.FromSeconds(10);

    private readonly PacotesDeAutomacao _pacotes;
    private readonly AmbientesPython _python;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly ConferenciaDosRequisitos? _conferencia;
    private readonly Lock _trava = new();
    private readonly Dictionary<(string Tipo, string Chave, string Versao), JsonObject> _itens = new();
    private readonly Dictionary<(string Tipo, string Chave, string Versao), DateTimeOffset> _progressoContadoEm = new();
    private long _revisao;

    /// <param name="conferencia">Sem ela (testes antigos), os requisitos não são conferidos.</param>
    public PreparoAntecipado(PacotesDeAutomacao pacotes, AmbientesPython python, Registro registro, TimeProvider relogio,
                             ConferenciaDosRequisitos? conferencia = null)
    {
        _pacotes = pacotes;
        _python = python;
        _registro = registro;
        _relogio = relogio;
        _conferencia = conferencia;
    }

    /// <summary>Uma versão acabou de ficar pronta (o núcleo manda o inventário de novo).</summary>
    public Action? Preparou { get; set; }

    public IEnumerable<JsonObject> Itens(long revisao)
    {
        lock (_trava)
        {
            return _revisao == revisao ? _itens.Values.ToList() : [];
        }
    }

    public async Task<bool> ConvergirAsync(long revisao, JsonArray? automacoes, JsonArray? runtimes, PortalHttps portal, Func<string?> token,
        Func<bool> vigente, Action informar, CancellationToken cancelamento)
    {
        lock (_trava)
        {
            if (_revisao != revisao)
            {
                _itens.Clear();
                _progressoContadoEm.Clear();
                _revisao = revisao;
            }
        }

        bool tudoPronto = true;
        foreach (JsonNode? item in automacoes ?? new JsonArray())
        {
            cancelamento.ThrowIfCancellationRequested();
            if (!vigente() || token() is not { } sessao)
            {
                return false;
            }
            if (P.Texto(item, "kind") != "A" || P.Texto(item, "key") is not { } chave || P.Texto(item, "version") is not { } versao)
            {
                continue;
            }

            var id = ("automation", chave, versao);
            if (Estado(id) == "ok")
            {
                continue;
            }

            if (item?["requisitos"] is JsonObject requisitos && _conferencia is not null)
            {
                IReadOnlyList<MotivoDeNaoAtender> motivos = await _conferencia.ConferirAsync(requisitos, cancelamento);
                if (!vigente())
                {
                    return false;
                }

                if (motivos.Count > 0)
                {
                    if (Marcar(id, "nao_atende", motivos: motivos))
                    {
                        _registro.Aviso("preparo.nao_atende", "a máquina não atende aos requisitos da versão; não foi preparada",
                            new { chave, versao, requisitos = motivos.Select(m => m.Requisito).ToList() });
                        informar();
                    }

                    tudoPronto = false;
                    continue;
                }
            }

            (string, string, string)? runtimeAberto = null;
            try
            {
                PacoteInstalado pacote = await _pacotes.PrepararAntecipadoAsync(portal, sessao, chave, versao,
                    (passo, progresso) => Andar(id, passo, progresso, informar), cancelamento);
                EntradaDaAutomacao entrada = EntradaDaAutomacao.Do(pacote.Manifesto.Manifesto);
                if (!vigente())
                {
                    return false;
                }

                if (Marcar(id, "preparando"))
                {
                    informar();
                }

                string? executavelPython = null;
                if (entrada.UsaOCanal)
                {
                    string versaoPython = AmbientesPython.VersaoPedida(pacote.Pasta);
                    var doRuntime = ("runtime", AmbientesPython.ChaveDoRuntime, versaoPython);
                    bool pedido = runtimes?.Any(r => P.Texto(r, "key") == AmbientesPython.ChaveDoRuntime && P.Texto(r, "version") == versaoPython) == true;
                    AndamentoDoPreparo? andamentoDoRuntime = null;
                    if (pedido && Estado(doRuntime) != "ok")
                    {
                        runtimeAberto = doRuntime;
                        andamentoDoRuntime = (passo, progresso) => Andar(doRuntime, passo, progresso, informar);
                    }

                    executavelPython = await _python.PrepararAsync(portal, token() ?? sessao, pacote, entrada.Modulo ?? "", andamentoDoRuntime, cancelamento);
                    if (pedido && Marcar(doRuntime, "ok"))
                    {
                        informar();
                    }

                    runtimeAberto = null;
                }

                (string executavel, _) = entrada.Comando(pacote.Pasta, executavelPython);
                if (!File.Exists(executavel))
                {
                    throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "o executável necessário não está disponível");
                }

                if (Marcar(id, "ok"))
                {
                    informar();
                    Preparou?.Invoke();
                }
            }
            catch (FalhaDoPacote ex)
            {
                Falhou(id, runtimeAberto, ex.Codigo, informar);
                _registro.Aviso("preparo.recusado", "a versão ainda não está pronta", new { chave, versao, codigo = ex.Codigo });
                tudoPronto = false;
            }
            catch (PortalInalcancavel ex)
            {
                // O que já chegou fica em recebidos\: a próxima volta continua de onde parou.
                Falhou(id, runtimeAberto, "PACKAGE_UNAVAILABLE", informar);
                _registro.Aviso("preparo.sem_portal", "o download foi interrompido; continua de onde parou na próxima volta",
                    new { chave, versao, erro = ex.Message });
                tudoPronto = false;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TimeoutException
                                           or InvalidDataException)
            {
                Falhou(id, runtimeAberto, "PACKAGE_PREPARATION_FAILED", informar);
                _registro.Aviso("preparo.falhou", "a versão ainda não está pronta", new { chave, versao, tipo = ex.GetType().Name });
                tudoPronto = false;
            }
        }

        return tudoPronto;
    }

    /// <summary>Um passo do download ou da conferência. O progresso sozinho sai no máximo a cada <see cref="IntervaloDoProgresso"/>.</summary>
    private void Andar((string Tipo, string Chave, string Versao) id, PassoDoPreparo passo, int? progresso, Action informar)
    {
        string estado = passo == PassoDoPreparo.Baixando ? "baixando" : "verificando";
        DateTimeOffset agora = _relogio.GetUtcNow();
        lock (_trava)
        {
            if (estado == "baixando" && _itens.TryGetValue(id, out JsonObject? atual) && P.Texto(atual, "state") == "baixando"
                && _progressoContadoEm.TryGetValue(id, out DateTimeOffset contadoEm) && agora - contadoEm < IntervaloDoProgresso)
            {
                return;
            }
        }

        if (!Marcar(id, estado, progresso: estado == "baixando" ? progresso ?? 0 : null))
        {
            return;
        }

        if (estado == "baixando")
        {
            lock (_trava)
            {
                _progressoContadoEm[id] = agora;
            }
        }

        informar();
    }

    private void Falhou((string Tipo, string Chave, string Versao) id, (string, string, string)? runtimeAberto, string codigo, Action informar)
    {
        bool mudou = Marcar(id, "falhou", codigo);
        if (runtimeAberto is { } runtime && Estado(runtime) != "ok")
        {
            mudou |= Marcar(runtime, "falhou", codigo);
        }

        if (mudou)
        {
            informar();
        }
    }

    private string? Estado((string Tipo, string Chave, string Versao) id)
    {
        lock (_trava)
        {
            return _itens.TryGetValue(id, out JsonObject? item) ? P.Texto(item, "state") : null;
        }
    }

    /// <summary>
    /// Grava o item. O <c>since</c> só muda quando o estado muda (o progresso e os motivos não). <c>false</c> se nada mudou
    /// (não precisa contar de novo).
    /// </summary>
    private bool Marcar((string Tipo, string Chave, string Versao) id, string estado, string? codigo = null, int? progresso = null,
                        IReadOnlyList<MotivoDeNaoAtender>? motivos = null)
    {
        lock (_trava)
        {
            _itens.TryGetValue(id, out JsonObject? anterior);
            string desde = anterior is not null && P.Texto(anterior, "state") == estado && P.Texto(anterior, "since") is { } jaDesde
                ? jaDesde
                : Tempo.Formatar(_relogio.GetUtcNow());
            var item = new JsonObject
            {
                ["kind"] = id.Tipo,
                ["key"] = id.Chave,
                ["version"] = id.Versao,
                ["state"] = estado,
                ["since"] = desde,
            };
            if (progresso is { } quanto)
            {
                item["progresso"] = Math.Clamp(quanto, 0, 100);
            }

            if (motivos is { Count: > 0 })
            {
                item["motivos"] = new JsonArray(motivos
                    .Take(ConferenciaDosRequisitos.MaximoDeMotivos)
                    .Select(m => (JsonNode?)new JsonObject { ["requisito"] = m.Requisito, ["detalhe"] = m.Detalhe })
                    .ToArray());
            }

            if (codigo is not null)
            {
                item["error_code"] = codigo;
            }

            if (anterior is not null && JsonNode.DeepEquals(anterior, item))
            {
                return false;
            }

            _itens[id] = item;
            return true;
        }
    }
}
