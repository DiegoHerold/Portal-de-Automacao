using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Versoes;

/// <summary>Prepara as versões atribuídas. Somente o commit de uma tentativa pode lançar a automação.</summary>
public sealed class PreparoAntecipado(PacotesDeAutomacao pacotes, AmbientesPython python, Registro registro, TimeProvider relogio)
{
    private readonly Dictionary<(string Tipo, string Chave, string Versao), JsonObject> _itens = new();
    private long _revisao;

    public IEnumerable<JsonObject> Itens(long revisao) =>
        _revisao == revisao ? _itens.Values : [];

    public async Task<bool> ConvergirAsync(long revisao, JsonArray? automacoes, JsonArray? runtimes, PortalHttps portal, Func<string?> token,
        Func<bool> vigente, Action informar, CancellationToken cancelamento)
    {
        if (_revisao != revisao)
        {
            _itens.Clear();
            _revisao = revisao;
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
            if (_itens.TryGetValue(id, out JsonObject? pronto) && P.Texto(pronto, "state") == "ok")
            {
                continue;
            }
            Marcar(id, "preparando");
            informar();
            try
            {
                PacoteInstalado pacote = await pacotes.PrepararAntecipadoAsync(portal, sessao, chave, versao, cancelamento);
                EntradaDaAutomacao entrada = EntradaDaAutomacao.Do(pacote.Manifesto.Manifesto);
                if (!vigente())
                {
                    return false;
                }
                string? executavelPython = entrada.UsaOCanal
                    ? await python.PrepararAsync(portal, token() ?? sessao, pacote, entrada.Modulo ?? "", cancelamento)
                    : null;
                if (executavelPython is not null)
                {
                    string versaoPython = AmbientesPython.VersaoPedida(pacote.Pasta);
                    if (runtimes?.Any(r => P.Texto(r, "key") == AmbientesPython.ChaveDoRuntime && P.Texto(r, "version") == versaoPython) == true)
                    {
                        Marcar(("runtime", AmbientesPython.ChaveDoRuntime, versaoPython), "ok");
                    }
                }
                (string executavel, _) = entrada.Comando(pacote.Pasta, executavelPython);
                if (!File.Exists(executavel))
                {
                    throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "o executável necessário não está disponível");
                }
                Marcar(id, "ok");
            }
            catch (FalhaDoPacote ex)
            {
                Marcar(id, "falhou", ex.Codigo);
                registro.Aviso("preparo.recusado", "a versão ainda não está pronta", new { chave, versao, codigo = ex.Codigo });
                tudoPronto = false;
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TimeoutException)
            {
                Marcar(id, "falhou", "PACKAGE_PREPARATION_FAILED");
                registro.Aviso("preparo.falhou", "a versão ainda não está pronta", new { chave, versao, tipo = ex.GetType().Name });
                tudoPronto = false;
            }
            informar();
        }
        return tudoPronto;
    }

    private void Marcar((string Tipo, string Chave, string Versao) id, string estado, string? codigo = null)
    {
        var item = new JsonObject
        {
            ["kind"] = id.Tipo,
            ["key"] = id.Chave,
            ["version"] = id.Versao,
            ["state"] = estado,
            ["since"] = Tempo.Formatar(relogio.GetUtcNow()),
        };
        if (codigo is not null) item["error_code"] = codigo;
        _itens[id] = item;
    }
}
