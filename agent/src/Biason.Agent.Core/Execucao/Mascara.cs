using System.Text.Json.Nodes;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// Os valores dos campos ocultos dos segredos entregues a uma tentativa (plano, seção 7.4, item 5): tudo o que sai da
/// automação (eventos do SDK, linhas da saída, o resumo do fim) passa por aqui antes da fila em disco e do Portal. O SDK
/// mascara também; esta é a segunda barreira, a do serviço. Valor curto demais (menos de 4 caracteres) não entra: apagaria
/// palavras comuns.
/// </summary>
public sealed class Mascara
{
    public const string Marca = "***";
    public const int MinimoParaMascarar = 4;

    private readonly object _trava = new();
    private string[] _valores = [];

    public int Quantos
    {
        get
        {
            lock (_trava)
            {
                return _valores.Length;
            }
        }
    }

    public void Adicionar(IEnumerable<string> valores)
    {
        lock (_trava)
        {
            // O mais longo primeiro: um valor pode conter o outro.
            _valores = [.. _valores.Concat(valores.Where(v => v.Length >= MinimoParaMascarar)).Distinct(StringComparer.Ordinal)
                .OrderByDescending(v => v.Length)];
        }
    }

    public string Aplicar(string texto)
    {
        string[] valores;
        lock (_trava)
        {
            valores = _valores;
        }

        foreach (string valor in valores)
        {
            if (texto.Contains(valor, StringComparison.Ordinal))
            {
                texto = texto.Replace(valor, Marca, StringComparison.Ordinal);
            }
        }

        return texto;
    }

    /// <summary>Cada texto do JSON (valores e chaves de objeto), num nó novo.</summary>
    public JsonNode? Aplicar(JsonNode? no)
    {
        if (Quantos == 0 || no is null)
        {
            return no?.DeepClone();
        }

        switch (no)
        {
            case JsonObject objeto:
                var novo = new JsonObject();
                foreach ((string chave, JsonNode? valor) in objeto)
                {
                    string chaveMascarada = Aplicar(chave);
                    if (!novo.ContainsKey(chaveMascarada))
                    {
                        novo[chaveMascarada] = Aplicar(valor);
                    }
                }

                return novo;
            case JsonArray lista:
                return new JsonArray([.. lista.Select(Aplicar)]);
            case JsonValue valor when valor.TryGetValue(out string? texto):
                return JsonValue.Create(Aplicar(texto));
            default:
                return no.DeepClone();
        }
    }
}
