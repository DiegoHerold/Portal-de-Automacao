using System.Globalization;

namespace Biason.Agent.Comum;

/// <summary>Horários como o contrato pede: RFC 3339 em UTC com <c>Z</c> e milissegundos.</summary>
public static class Tempo
{
    public static string Formatar(DateTimeOffset quando)
    {
        return quando.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss.fff'Z'", CultureInfo.InvariantCulture);
    }

    public static DateTimeOffset? Ler(string? texto)
    {
        if (string.IsNullOrWhiteSpace(texto))
        {
            return null;
        }

        bool lido = DateTimeOffset.TryParse(
            texto,
            CultureInfo.InvariantCulture,
            DateTimeStyles.AssumeUniversal | DateTimeStyles.AdjustToUniversal,
            out DateTimeOffset resultado);
        return lido ? resultado : null;
    }
}
