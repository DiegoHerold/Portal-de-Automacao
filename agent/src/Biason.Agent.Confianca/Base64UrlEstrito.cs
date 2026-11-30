using System.Buffers.Text;

namespace Biason.Agent.Confianca;

/// <summary>base64url sem padding, estrito: só <c>A-Z a-z 0-9 - _</c>, sem <c>=</c> e sem bits sobrando no fim.</summary>
internal static class Base64UrlEstrito
{
    public static bool TentarDecodificar(string texto, out byte[] bytes)
    {
        bytes = [];
        if (texto.Length % 4 == 1)
        {
            return false;
        }

        if (!texto.All(EhDoAlfabeto))
        {
            return false;
        }

        string base64Padrao = texto.Replace('-', '+').Replace('_', '/');
        string comPadding = base64Padrao + new string('=', (4 - (texto.Length % 4)) % 4);
        byte[] decodificado = Convert.FromBase64String(comPadding);

        // Com bits sobrando no fim, dois textos diferentes dariam os mesmos bytes: só vale a forma canônica.
        if (Base64Url.EncodeToString(decodificado) != texto)
        {
            return false;
        }

        bytes = decodificado;
        return true;
    }

    private static bool EhDoAlfabeto(char caractere) =>
        char.IsAsciiLetterOrDigit(caractere) || caractere == '-' || caractere == '_';
}
