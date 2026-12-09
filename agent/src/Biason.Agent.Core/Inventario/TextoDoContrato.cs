namespace Biason.Agent.Core.Inventario;

/// <summary>Textos que cabem no <c>maxLength</c> do contrato, cortados sem partir um caractere.</summary>
public static class TextoDoContrato
{
    /// <summary>Sem espaços nas pontas e com no máximo <paramref name="maximo"/> caracteres. Vazio vira <c>null</c>.</summary>
    public static string? Limpo(string? texto, int maximo)
    {
        if (texto is null)
        {
            return null;
        }

        string limpo = texto.Trim();
        return limpo.Length == 0 ? null : Cortar(limpo, maximo);
    }

    public static string Cortar(string texto, int maximo)
    {
        ArgumentNullException.ThrowIfNull(texto);
        if (texto.Length <= maximo)
        {
            return texto;
        }

        int fim = maximo;
        if (fim > 0 && char.IsHighSurrogate(texto[fim - 1]))
        {
            fim--; // não deixa meio par de surrogates no fim
        }

        return texto[..fim].TrimEnd();
    }
}
