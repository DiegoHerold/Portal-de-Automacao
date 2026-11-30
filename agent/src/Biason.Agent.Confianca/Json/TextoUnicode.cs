using System.Buffers.Text;

namespace Biason.Agent.Confianca.Json;

internal static class TextoUnicode
{
    /// <summary>Há surrogate sem par no texto? (Não é UTF-8 válido quando codificado.)</summary>
    public static bool TemSurrogateSolto(string texto)
    {
        for (int i = 0; i < texto.Length; i++)
        {
            char atual = texto[i];
            if (char.IsLowSurrogate(atual))
            {
                return true;
            }

            if (!char.IsHighSurrogate(atual))
            {
                continue;
            }

            bool temPar = i + 1 < texto.Length && char.IsLowSurrogate(texto[i + 1]);
            if (!temPar)
            {
                return true;
            }

            i++;
        }

        return false;
    }

    /// <summary>
    /// Mesma pergunta sobre o texto cru de uma string JSON, ainda com os escapes. O
    /// <c>Utf8JsonReader.GetString()</c> troca <c>\ud800</c> solto por U+FFFD sem avisar, então a conferência
    /// é feita antes, nos escapes <c>\uXXXX</c>. (Surrogate literal não existe: o documento já passou por
    /// UTF-8 válido.)
    /// </summary>
    public static bool EscapesTemSurrogateSolto(ReadOnlySpan<byte> textoCru)
    {
        int i = 0;
        while (i < textoCru.Length)
        {
            if (textoCru[i] != (byte)'\\')
            {
                i++;
                continue;
            }

            if (textoCru[i + 1] != (byte)'u')
            {
                i += 2;
                continue;
            }

            char unidade = LerEscapeU(textoCru.Slice(i + 2, 4));
            i += 6;
            if (char.IsLowSurrogate(unidade))
            {
                return true;
            }

            if (!char.IsHighSurrogate(unidade))
            {
                continue;
            }

            bool seguidoDeEscapeU = i + 6 <= textoCru.Length && textoCru[i] == (byte)'\\' && textoCru[i + 1] == (byte)'u';
            if (!seguidoDeEscapeU || !char.IsLowSurrogate(LerEscapeU(textoCru.Slice(i + 2, 4))))
            {
                return true;
            }

            i += 6;
        }

        return false;
    }

    private static char LerEscapeU(ReadOnlySpan<byte> quatroDigitosHex)
    {
        // O Utf8JsonReader já validou a sintaxe do escape; aqui só se converte.
        Utf8Parser.TryParse(quatroDigitosHex, out ushort unidade, out _, 'x');
        return (char)unidade;
    }
}
