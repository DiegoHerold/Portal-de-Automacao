using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;

namespace Biason.Agent.Core.Implantacao;

/// <summary>
/// Fase 4: o que o Portal entende além do contrato básico (<c>recursos</c> do estado desejado,
/// <c>contracts/desired-state/v1</c>). Vale o último estado desejado recebido, de qualquer revisão (trocar de Portal pode
/// voltar a contagem das revisões), guardado em <c>estado\recursos.json</c> para a próxima partida. Sem o recurso, o Agent
/// conta só o que o contrato básico aceita: o Portal antigo recusa o que não conhece.
/// </summary>
public sealed class RecursosDoPortal
{
    /// <summary>Aceita o inventário em <c>agent.profile.updated</c>.</summary>
    public const string Inventario = "inventario";

    /// <summary>Aceita as etapas, os estados <c>testando</c> e <c>aguardando_configuracao</c>, o relatório e <c>IMPLANTACAO_PENDENTE</c>.</summary>
    public const string Implantacao = "implantacao";

    /// <summary>Agent 0.5.0: entrega as variáveis de ambiente das versões (<c>automations[].ambiente</c> e a rota do preparo).</summary>
    public const string Ambiente = "ambiente";

    private readonly string? _arquivo;
    private readonly Lock _trava = new();
    private HashSet<string> _atuais;

    /// <param name="pastaDoEstado"><c>null</c>: só na memória (testes).</param>
    public RecursosDoPortal(string? pastaDoEstado)
    {
        _arquivo = pastaDoEstado is null ? null : Path.Combine(pastaDoEstado, "recursos.json");
        _atuais = Ler(_arquivo);
    }

    public bool ComInventario => Tem(Inventario);

    public bool ComImplantacao => Tem(Implantacao);

    public bool Tem(string recurso)
    {
        lock (_trava)
        {
            return _atuais.Contains(recurso);
        }
    }

    /// <summary>Os recursos do estado desejado que acabou de chegar (sem o campo: nenhum). <c>true</c> se mudaram.</summary>
    public bool Receber(JsonObject? desejado)
    {
        var novos = new HashSet<string>(StringComparer.Ordinal);
        if (desejado?["recursos"] is JsonArray lista)
        {
            foreach (JsonNode? recurso in lista)
            {
                if (recurso is JsonValue valor && valor.TryGetValue(out string? nome) && nome is Inventario or Implantacao or Ambiente)
                {
                    novos.Add(nome);
                }
            }
        }

        lock (_trava)
        {
            if (novos.SetEquals(_atuais))
            {
                return false;
            }

            _atuais = novos;
            if (_arquivo is not null)
            {
                try
                {
                    ArquivoAtomico.GravarTexto(_arquivo, new JsonArray(novos.Order(StringComparer.Ordinal).Select(r => (JsonNode?)r).ToArray()).ToJsonString());
                }
                catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
                {
                    // Fica na memória: o próximo estado desejado grava de novo.
                }
            }

            return true;
        }
    }

    private static HashSet<string> Ler(string? arquivo)
    {
        var lidos = new HashSet<string>(StringComparer.Ordinal);
        try
        {
            if (arquivo is not null && File.Exists(arquivo) && JsonNode.Parse(File.ReadAllText(arquivo)) is JsonArray lista)
            {
                foreach (JsonNode? recurso in lista)
                {
                    if (recurso is JsonValue valor && valor.TryGetValue(out string? nome) && nome is Inventario or Implantacao or Ambiente)
                    {
                        lidos.Add(nome);
                    }
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            // Ilegível: contrato básico até o próximo estado desejado.
        }

        return lidos;
    }
}
