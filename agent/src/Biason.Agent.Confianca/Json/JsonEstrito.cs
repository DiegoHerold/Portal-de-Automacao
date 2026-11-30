using System.Text.Json;
using System.Text.Unicode;

namespace Biason.Agent.Confianca.Json;

/// <summary>
/// Lê JSON no perfil do contrato (<c>contracts/release/v1/README.md</c>, "Formato"). Recusa com
/// <see cref="CodigoDeRecusa.ManifestoInvalido"/>: documento acima do limite, BOM, texto que não é UTF-8,
/// JSON ilegível (NaN, comentário, vírgula sobrando), texto depois do JSON, número com casa decimal ou
/// expoente, inteiro fora de ±(2^53-1), chave repetida e surrogate solto. <c>-0</c> vira <c>0</c>.
/// </summary>
public static class JsonEstrito
{
    /// <summary>Os documentos do contrato têm no máximo 5 níveis; 64 é o padrão do System.Text.Json.</summary>
    public const int ProfundidadeMaxima = 64;

    private static ReadOnlySpan<byte> Bom => [0xEF, 0xBB, 0xBF];

    public static ValorJson Ler(ReadOnlySpan<byte> documento, int limiteEmBytes)
    {
        if (documento.Length > limiteEmBytes)
        {
            throw Invalido($"documento acima de {limiteEmBytes} bytes");
        }

        if (documento.StartsWith(Bom))
        {
            throw Invalido("documento começa com BOM");
        }

        if (!Utf8.IsValid(documento))
        {
            throw Invalido("o documento não é UTF-8");
        }

        var opcoes = new JsonReaderOptions
        {
            CommentHandling = JsonCommentHandling.Disallow,
            AllowTrailingCommas = false,
            MaxDepth = ProfundidadeMaxima,
        };
        var leitor = new Utf8JsonReader(documento, opcoes);
        try
        {
            Avancar(ref leitor);
            ValorJson valor = LerValor(ref leitor);
            if (leitor.Read())
            {
                throw Invalido("texto depois do JSON");
            }

            return valor;
        }
        catch (JsonException erro)
        {
            throw Invalido($"JSON ilegível: {erro.Message}", erro);
        }
    }

    private static ValorJson LerValor(ref Utf8JsonReader leitor)
    {
        switch (leitor.TokenType)
        {
            case JsonTokenType.StartObject:
                return LerObjeto(ref leitor);
            case JsonTokenType.StartArray:
                return LerLista(ref leitor);
            case JsonTokenType.String:
                return new JsonTexto(LerTexto(ref leitor));
            case JsonTokenType.Number:
                return LerInteiro(ref leitor);
            case JsonTokenType.True:
                return new JsonBooleano(true);
            case JsonTokenType.False:
                return new JsonBooleano(false);
            case JsonTokenType.Null:
                return JsonNulo.Instancia;
            default:
                throw Invalido($"valor inesperado: {leitor.TokenType}");
        }
    }

    private static JsonObjeto LerObjeto(ref Utf8JsonReader leitor)
    {
        var membros = new Dictionary<string, ValorJson>(StringComparer.Ordinal);
        Avancar(ref leitor);
        while (leitor.TokenType != JsonTokenType.EndObject)
        {
            string chave = LerTexto(ref leitor);
            Avancar(ref leitor);
            ValorJson valor = LerValor(ref leitor);
            if (!membros.TryAdd(chave, valor))
            {
                throw Invalido($"chave JSON repetida: {Resumir(chave)}");
            }

            Avancar(ref leitor);
        }

        return new JsonObjeto(membros);
    }

    private static JsonLista LerLista(ref Utf8JsonReader leitor)
    {
        var itens = new List<ValorJson>();
        Avancar(ref leitor);
        while (leitor.TokenType != JsonTokenType.EndArray)
        {
            itens.Add(LerValor(ref leitor));
            Avancar(ref leitor);
        }

        return new JsonLista(itens);
    }

    private static string LerTexto(ref Utf8JsonReader leitor)
    {
        if (leitor.ValueIsEscaped && TextoUnicode.EscapesTemSurrogateSolto(leitor.ValueSpan))
        {
            throw Invalido("texto com surrogate solto (não é UTF-8 válido)");
        }

        return leitor.GetString()!;
    }

    private static JsonInteiro LerInteiro(ref Utf8JsonReader leitor)
    {
        if (leitor.ValueSpan.IndexOfAny(".eE"u8) >= 0)
        {
            throw Invalido("número com casa decimal ou expoente");
        }

        bool cabeEmLong = leitor.TryGetInt64(out long valor);
        if (!cabeEmLong || valor > Limites.MaiorInteiro || valor < -Limites.MaiorInteiro)
        {
            throw Invalido("inteiro fora de ±(2^53-1)");
        }

        return new JsonInteiro(valor);
    }

    private static void Avancar(ref Utf8JsonReader leitor)
    {
        if (!leitor.Read())
        {
            throw Invalido("JSON incompleto");
        }
    }

    private static string Resumir(string texto) => texto.Length <= 60 ? texto : texto[..60];

    private static PublicacaoRecusada Invalido(string detalhe, Exception? causa = null) =>
        new(CodigoDeRecusa.ManifestoInvalido, detalhe, causa);
}
