using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Validador de JSON Schema (2020-12) só com as palavras que <c>contracts/</c> usa: <c>$ref</c> (entre arquivos e
/// <c>#/$defs</c>), <c>type</c>, <c>enum</c>, <c>const</c>, <c>required</c>, <c>properties</c>,
/// <c>additionalProperties</c>, <c>propertyNames</c>, <c>min/maxProperties</c>, <c>items</c>, <c>min/maxItems</c>,
/// <c>uniqueItems</c>, <c>min/maxLength</c> (em caracteres Unicode), <c>pattern</c>, <c>minimum</c>, <c>maximum</c>,
/// <c>allOf</c>, <c>anyOf</c>, <c>oneOf</c>, <c>not</c> e <c>if/then/else</c> (<c>format</c> não valida, como o padrão).
/// Lê os schemas direto de <c>contracts/</c>: o que o Agent manda é conferido com o mesmo arquivo que o Portal usa.
/// </summary>
internal static class ValidadorDeSchema
{
    private static readonly Dictionary<string, JsonNode> Lidos = new(StringComparer.OrdinalIgnoreCase);

    /// <summary>Os erros do <paramref name="payload"/> de <paramref name="tipo"/> (pelo <c>messages/message-types.json</c>).</summary>
    public static IReadOnlyList<string> ErrosDoPayload(string tipo, JsonNode? payload)
    {
        string esquema = Contratos.Ler("messages", "message-types.json")[tipo]?["schema"]?.GetValue<string>()
            ?? throw new InvalidOperationException($"{tipo} não está em message-types.json");
        return Erros(payload, esquema.Split('/'));
    }

    /// <summary>Os erros de <paramref name="instancia"/> contra o schema em <c>contracts/&lt;partes&gt;</c>.</summary>
    public static IReadOnlyList<string> Erros(JsonNode? instancia, params string[] partes)
    {
        string arquivo = Path.GetFullPath(Path.Combine([Contratos.Raiz, "contracts", .. partes]));
        var erros = new List<string>();
        // Pelo texto: os números ficam como o JSON do fio (inteiro é inteiro), qualquer que seja o tipo no JsonNode.
        JsonNode? lida = instancia is null ? null : JsonNode.Parse(instancia.ToJsonString());
        Validar(lida, Ler(arquivo), arquivo, "$", erros);
        return erros;
    }

    public static void Conferir(string tipo, JsonNode? payload)
    {
        IReadOnlyList<string> erros = ErrosDoPayload(tipo, payload);
        Assert.True(erros.Count == 0, $"{tipo} fora do contrato:\n{string.Join("\n", erros)}\n{payload?.ToJsonString()}");
    }

    private static JsonNode Ler(string arquivo)
    {
        lock (Lidos)
        {
            if (!Lidos.TryGetValue(arquivo, out JsonNode? esquema))
            {
                Lidos[arquivo] = esquema = JsonNode.Parse(File.ReadAllText(arquivo)) ?? throw new InvalidOperationException(arquivo);
            }

            return esquema;
        }
    }

    private static void Validar(JsonNode? valor, JsonNode? esquema, string arquivo, string onde, List<string> erros)
    {
        if (esquema is JsonValue booleano && booleano.TryGetValue(out bool aceita))
        {
            if (!aceita)
            {
                erros.Add($"{onde}: não permitido");
            }

            return;
        }

        if (esquema is not JsonObject regras)
        {
            return;
        }

        if (regras["$ref"] is JsonValue refNo && refNo.TryGetValue(out string? referencia))
        {
            (JsonNode alvo, string arquivoDoAlvo) = Resolver(referencia, arquivo);
            Validar(valor, alvo, arquivoDoAlvo, onde, erros);
        }

        if (regras["type"] is { } tipo)
        {
            var tipos = tipo is JsonArray lista ? lista.Select(t => t!.GetValue<string>()).ToList() : [tipo.GetValue<string>()];
            if (!tipos.Any(t => DoTipo(valor, t)))
            {
                erros.Add($"{onde}: esperado {string.Join("|", tipos)}, veio {Tipo(valor)}");
                return;
            }
        }

        if (regras.ContainsKey("const"))
        {
            if (!JsonNode.DeepEquals(valor, regras["const"]))
            {
                erros.Add($"{onde}: esperado {regras["const"]?.ToJsonString() ?? "null"}");
            }
        }

        if (regras["enum"] is JsonArray opcoes && !opcoes.Any(o => JsonNode.DeepEquals(o, valor)))
        {
            erros.Add($"{onde}: {valor?.ToJsonString() ?? "null"} fora de {opcoes.ToJsonString()}");
        }

        switch (valor)
        {
            case JsonObject objeto:
                Objeto(objeto, regras, arquivo, onde, erros);
                break;
            case JsonArray lista:
                Lista(lista, regras, arquivo, onde, erros);
                break;
            case JsonValue simples when simples.GetValueKind() == JsonValueKind.String:
                Texto(simples.GetValue<string>(), regras, onde, erros);
                break;
            case JsonValue numero when numero.GetValueKind() == JsonValueKind.Number:
                Numero(numero.GetValue<double>(), regras, onde, erros);
                break;
        }

        if (regras["allOf"] is JsonArray todos)
        {
            foreach (JsonNode? parte in todos)
            {
                Validar(valor, parte, arquivo, onde, erros);
            }
        }

        if (regras["anyOf"] is JsonArray algum && !algum.Any(parte => Passa(valor, parte, arquivo)))
        {
            erros.Add($"{onde}: nenhuma opção de anyOf serve");
        }

        if (regras["oneOf"] is JsonArray umSo)
        {
            int servem = umSo.Count(parte => Passa(valor, parte, arquivo));
            if (servem != 1)
            {
                erros.Add($"{onde}: {servem} opções de oneOf servem (deve ser 1)");
            }
        }

        if (regras["not"] is { } nao && Passa(valor, nao, arquivo))
        {
            erros.Add($"{onde}: não devia servir em 'not'");
        }

        if (regras["if"] is { } se)
        {
            if (Passa(valor, se, arquivo))
            {
                if (regras["then"] is { } entao)
                {
                    Validar(valor, entao, arquivo, onde, erros);
                }
            }
            else if (regras["else"] is { } senao)
            {
                Validar(valor, senao, arquivo, onde, erros);
            }
        }
    }

    private static void Objeto(JsonObject objeto, JsonObject regras, string arquivo, string onde, List<string> erros)
    {
        if (regras["required"] is JsonArray obrigatorios)
        {
            foreach (string campo in obrigatorios.Select(c => c!.GetValue<string>()))
            {
                if (!objeto.ContainsKey(campo))
                {
                    erros.Add($"{onde}: falta {campo}");
                }
            }
        }

        JsonObject? propriedades = regras["properties"] as JsonObject;
        foreach ((string campo, JsonNode? conteudo) in objeto)
        {
            if (propriedades is not null && propriedades.TryGetPropertyValue(campo, out JsonNode? esquemaDoCampo))
            {
                Validar(conteudo, esquemaDoCampo, arquivo, $"{onde}.{campo}", erros);
            }
            else if (regras.TryGetPropertyValue("additionalProperties", out JsonNode? adicionais))
            {
                if (adicionais is JsonValue nao && nao.TryGetValue(out bool permitido) && !permitido)
                {
                    erros.Add($"{onde}: campo a mais '{campo}'");
                }
                else
                {
                    Validar(conteudo, adicionais, arquivo, $"{onde}.{campo}", erros);
                }
            }

            if (regras["propertyNames"] is { } nomes)
            {
                Validar(JsonValue.Create(campo), nomes, arquivo, $"{onde}[nome {campo}]", erros);
            }
        }

        if (regras["maxProperties"] is { } maximo && objeto.Count > maximo.GetValue<int>())
        {
            erros.Add($"{onde}: mais de {maximo} campos");
        }

        if (regras["minProperties"] is { } minimo && objeto.Count < minimo.GetValue<int>())
        {
            erros.Add($"{onde}: menos de {minimo} campos");
        }
    }

    private static void Lista(JsonArray lista, JsonObject regras, string arquivo, string onde, List<string> erros)
    {
        if (regras["maxItems"] is { } maximo && lista.Count > maximo.GetValue<int>())
        {
            erros.Add($"{onde}: mais de {maximo} itens");
        }

        if (regras["minItems"] is { } minimo && lista.Count < minimo.GetValue<int>())
        {
            erros.Add($"{onde}: menos de {minimo} itens");
        }

        if (regras["uniqueItems"] is JsonValue unicos && unicos.GetValue<bool>())
        {
            for (int i = 0; i < lista.Count; i++)
            {
                for (int j = i + 1; j < lista.Count; j++)
                {
                    if (JsonNode.DeepEquals(lista[i], lista[j]))
                    {
                        erros.Add($"{onde}: itens repetidos ({i} e {j})");
                    }
                }
            }
        }

        if (regras["items"] is { } itens)
        {
            for (int i = 0; i < lista.Count; i++)
            {
                Validar(lista[i], itens, arquivo, $"{onde}[{i}]", erros);
            }
        }
    }

    private static void Texto(string texto, JsonObject regras, string onde, List<string> erros)
    {
        int tamanho = texto.EnumerateRunes().Count();
        if (regras["maxLength"] is { } maximo && tamanho > maximo.GetValue<int>())
        {
            erros.Add($"{onde}: {tamanho} caracteres (máximo {maximo})");
        }

        if (regras["minLength"] is { } minimo && tamanho < minimo.GetValue<int>())
        {
            erros.Add($"{onde}: {tamanho} caracteres (mínimo {minimo})");
        }

        if (regras["pattern"] is { } padrao && !Regex.IsMatch(texto, padrao.GetValue<string>()))
        {
            erros.Add($"{onde}: '{texto}' fora do padrão {padrao}");
        }
    }

    private static void Numero(double numero, JsonObject regras, string onde, List<string> erros)
    {
        if (regras["minimum"] is { } minimo && numero < minimo.GetValue<double>())
        {
            erros.Add($"{onde}: {numero} abaixo de {minimo}");
        }

        if (regras["maximum"] is { } maximo && numero > maximo.GetValue<double>())
        {
            erros.Add($"{onde}: {numero} acima de {maximo}");
        }
    }

    private static bool Passa(JsonNode? valor, JsonNode? esquema, string arquivo)
    {
        var erros = new List<string>();
        Validar(valor, esquema, arquivo, "$", erros);
        return erros.Count == 0;
    }

    private static (JsonNode Alvo, string Arquivo) Resolver(string referencia, string arquivo)
    {
        string[] partes = referencia.Split('#', 2);
        string alvoArquivo = partes[0].Length == 0 ? arquivo : Path.GetFullPath(Path.Combine(Path.GetDirectoryName(arquivo)!, partes[0]));
        JsonNode alvo = Ler(alvoArquivo);
        if (partes.Length == 2 && partes[1].Length > 0)
        {
            foreach (string pedaco in partes[1].TrimStart('/').Split('/'))
            {
                alvo = alvo[pedaco.Replace("~1", "/").Replace("~0", "~")] ?? throw new InvalidOperationException($"{referencia} não existe");
            }
        }

        return (alvo, alvoArquivo);
    }

    private static bool DoTipo(JsonNode? valor, string tipo) => tipo switch
    {
        "null" => valor is null || (valor is JsonValue v && v.GetValueKind() == JsonValueKind.Null),
        "object" => valor is JsonObject,
        "array" => valor is JsonArray,
        "string" => valor is JsonValue s && s.GetValueKind() == JsonValueKind.String,
        "boolean" => valor is JsonValue b && b.GetValueKind() is JsonValueKind.True or JsonValueKind.False,
        "number" => valor is JsonValue n && n.GetValueKind() == JsonValueKind.Number,
        "integer" => valor is JsonValue i && i.GetValueKind() == JsonValueKind.Number && Math.Floor(i.GetValue<double>()) == i.GetValue<double>(),
        _ => throw new InvalidOperationException($"tipo desconhecido no schema: {tipo}"),
    };

    private static string Tipo(JsonNode? valor) => valor switch
    {
        null => "null",
        JsonObject => "object",
        JsonArray => "array",
        _ => valor.GetValueKind().ToString(),
    };
}
