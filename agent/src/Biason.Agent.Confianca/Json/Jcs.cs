using System.Globalization;
using System.Text;

namespace Biason.Agent.Confianca.Json;

/// <summary>
/// JSON canônico (JCS, RFC 8785) no perfil do contrato, em UTF-8: chaves ordenadas pelas unidades UTF-16,
/// sem espaços, inteiros em decimal e textos escapando só aspas, barra invertida e controles
/// (U+0000 a U+001F; <c>\b \f \n \r \t</c> na forma curta, os outros em <c>\u00xx</c> minúsculo).
/// </summary>
public static class Jcs
{
    private static readonly UTF8Encoding Utf8Estrito = new(encoderShouldEmitUTF8Identifier: false, throwOnInvalidBytes: true);

    /// <summary>Lê o JSON no perfil estrito (até o limite do envelope) e devolve o JCS.</summary>
    public static byte[] Canonicalizar(ReadOnlySpan<byte> json)
    {
        ValorJson valor = JsonEstrito.Ler(json, Limites.BytesDoEnvelope);
        return Canonicalizar(valor);
    }

    public static byte[] Canonicalizar(ValorJson valor)
    {
        var saida = new StringBuilder();
        Escrever(valor, saida);
        return Utf8Estrito.GetBytes(saida.ToString());
    }

    private static void Escrever(ValorJson valor, StringBuilder saida)
    {
        switch (valor)
        {
            case JsonNulo:
                saida.Append("null");
                break;
            case JsonBooleano booleano:
                saida.Append(booleano.Valor ? "true" : "false");
                break;
            case JsonInteiro inteiro:
                EscreverInteiro(inteiro.Valor, saida);
                break;
            case JsonTexto texto:
                EscreverTexto(texto.Valor, saida);
                break;
            case JsonLista lista:
                EscreverLista(lista, saida);
                break;
            case JsonObjeto objeto:
                EscreverObjeto(objeto, saida);
                break;
            default:
                throw new ArgumentException($"valor JSON desconhecido: {valor.GetType().Name}", nameof(valor));
        }
    }

    private static void EscreverInteiro(long valor, StringBuilder saida)
    {
        if (valor > Limites.MaiorInteiro || valor < -Limites.MaiorInteiro)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, "inteiro fora de ±(2^53-1)");
        }

        saida.Append(valor.ToString(CultureInfo.InvariantCulture));
    }

    private static void EscreverLista(JsonLista lista, StringBuilder saida)
    {
        saida.Append('[');
        for (int i = 0; i < lista.Itens.Count; i++)
        {
            if (i > 0)
            {
                saida.Append(',');
            }

            Escrever(lista.Itens[i], saida);
        }

        saida.Append(']');
    }

    private static void EscreverObjeto(JsonObjeto objeto, StringBuilder saida)
    {
        // RFC 8785, 3.2.3: a ordem é a das unidades UTF-16 (a comparação ordinal do .NET), não a dos code points.
        List<string> chaves = objeto.Membros.Keys.Order(StringComparer.Ordinal).ToList();
        saida.Append('{');
        for (int i = 0; i < chaves.Count; i++)
        {
            if (i > 0)
            {
                saida.Append(',');
            }

            EscreverTexto(chaves[i], saida);
            saida.Append(':');
            Escrever(objeto.Membros[chaves[i]], saida);
        }

        saida.Append('}');
    }

    private static void EscreverTexto(string texto, StringBuilder saida)
    {
        if (TextoUnicode.TemSurrogateSolto(texto))
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, "texto com surrogate solto (não é UTF-8 válido)");
        }

        saida.Append('"');
        foreach (char caractere in texto)
        {
            switch (caractere)
            {
                case '"':
                    saida.Append("\\\"");
                    break;
                case '\\':
                    saida.Append("\\\\");
                    break;
                case '\b':
                    saida.Append("\\b");
                    break;
                case '\f':
                    saida.Append("\\f");
                    break;
                case '\n':
                    saida.Append("\\n");
                    break;
                case '\r':
                    saida.Append("\\r");
                    break;
                case '\t':
                    saida.Append("\\t");
                    break;
                case < ' ':
                    saida.Append("\\u").Append(((int)caractere).ToString("x4", CultureInfo.InvariantCulture));
                    break;
                default:
                    saida.Append(caractere);
                    break;
            }
        }

        saida.Append('"');
    }
}
