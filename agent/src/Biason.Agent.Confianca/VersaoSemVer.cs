using System.Text.RegularExpressions;

namespace Biason.Agent.Confianca;

/// <summary>
/// Versões SemVer 2.0 comparadas pela precedência do SemVer: pré-lançamento antes do lançamento;
/// identificadores numéricos por número, os outros por ASCII; metadados depois do <c>+</c> não contam.
/// </summary>
public static class VersaoSemVer
{
    public static bool EhValida(string? versao) => versao is not null && Padroes.SemVer().IsMatch(versao);

    /// <summary>-1 se <paramref name="a"/> vem antes, 0 se têm a mesma precedência, 1 se vem depois. <see cref="FormatException"/> se alguma não é SemVer.</summary>
    public static int Comparar(string a, string b)
    {
        Partes versaoA = Separar(a);
        Partes versaoB = Separar(b);

        int resultado = CompararNumeros(versaoA.Maior, versaoB.Maior);
        if (resultado == 0)
        {
            resultado = CompararNumeros(versaoA.Menor, versaoB.Menor);
        }

        if (resultado == 0)
        {
            resultado = CompararNumeros(versaoA.Correcao, versaoB.Correcao);
        }

        if (resultado == 0)
        {
            resultado = CompararPreLancamentos(versaoA.PreLancamento, versaoB.PreLancamento);
        }

        return resultado;
    }

    private sealed record Partes(string Maior, string Menor, string Correcao, string[] PreLancamento);

    private static Partes Separar(string versao)
    {
        Match partes = versao is null ? Match.Empty : Padroes.SemVer().Match(versao);
        if (!partes.Success)
        {
            throw new FormatException($"versão fora do SemVer: {versao}");
        }

        string preLancamento = partes.Groups["pre"].Value;
        string[] identificadores = preLancamento.Length == 0 ? [] : preLancamento.Split('.');
        return new Partes(partes.Groups["maior"].Value, partes.Groups["menor"].Value, partes.Groups["correcao"].Value, identificadores);
    }

    private static int CompararPreLancamentos(string[] a, string[] b)
    {
        bool aEhLancamento = a.Length == 0;
        bool bEhLancamento = b.Length == 0;
        if (aEhLancamento || bEhLancamento)
        {
            // Sem pré-lançamento vem depois: 1.0.0-rc.1 < 1.0.0.
            return (aEhLancamento ? 1 : 0) - (bEhLancamento ? 1 : 0);
        }

        int emComum = Math.Min(a.Length, b.Length);
        for (int i = 0; i < emComum; i++)
        {
            int resultado = CompararIdentificadores(a[i], b[i]);
            if (resultado != 0)
            {
                return resultado;
            }
        }

        return Math.Sign(a.Length - b.Length);
    }

    private static int CompararIdentificadores(string a, string b)
    {
        bool aNumerico = a.All(char.IsAsciiDigit);
        bool bNumerico = b.All(char.IsAsciiDigit);
        if (aNumerico && bNumerico)
        {
            return CompararNumeros(a, b);
        }

        if (aNumerico != bNumerico)
        {
            // Numérico vem antes de alfanumérico.
            return aNumerico ? -1 : 1;
        }

        return Math.Sign(string.CompareOrdinal(a, b));
    }

    /// <summary>
    /// Números sem zero à esquerda (o SemVer não deixa), de qualquer tamanho: o de mais dígitos é o maior;
    /// com o mesmo tanto de dígitos, vale a ordem dos dígitos.
    /// </summary>
    private static int CompararNumeros(string a, string b)
    {
        if (a.Length != b.Length)
        {
            return a.Length < b.Length ? -1 : 1;
        }

        return Math.Sign(string.CompareOrdinal(a, b));
    }
}
