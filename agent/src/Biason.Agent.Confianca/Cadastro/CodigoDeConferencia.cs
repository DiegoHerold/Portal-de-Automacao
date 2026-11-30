using System.Security.Cryptography;
using System.Text;

namespace Biason.Agent.Confianca.Cadastro;

/// <summary>
/// O código que a máquina mostra e o administrador digita ao aprovar (<c>contracts/enrollment/v1</c>,
/// "Código de conferência"): <c>base32(SHA-256(prefixo + DER da SPKI))[0:10]</c>, no formato <c>XXXXX-XXXXX</c>.
/// </summary>
public static class CodigoDeConferencia
{
    public const string Prefixo = "portal-automacoes/agent-enrollment/1\n";

    private const string AlfabetoBase32 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
    private const int Simbolos = 10;

    public static string Calcular(ChavePublicaP256 chave)
    {
        ArgumentNullException.ThrowIfNull(chave);
        byte[] resumo = Resumo(chave);
        string base32 = Base32(resumo);
        string simbolos = base32[..Simbolos];
        return $"{simbolos[..5]}-{simbolos[5..]}";
    }

    /// <summary>SHA-256 do prefixo seguido do DER da SPKI.</summary>
    internal static byte[] Resumo(ChavePublicaP256 chave)
    {
        byte[] prefixo = Encoding.UTF8.GetBytes(Prefixo);
        byte[] dados = [.. prefixo, .. chave.SpkiDer.Span];
        return SHA256.HashData(dados);
    }

    /// <summary>Base32 do RFC 4648, sem padding: cada símbolo leva 5 bits, do mais alto para o mais baixo.</summary>
    private static string Base32(ReadOnlySpan<byte> dados)
    {
        var saida = new StringBuilder();
        int acumulado = 0;
        int bitsGuardados = 0;
        foreach (byte valor in dados)
        {
            acumulado = (acumulado << 8) | valor;
            bitsGuardados += 8;
            while (bitsGuardados >= 5)
            {
                bitsGuardados -= 5;
                saida.Append(AlfabetoBase32[(acumulado >> bitsGuardados) & 0b11111]);
            }

            acumulado &= (1 << bitsGuardados) - 1;
        }

        if (bitsGuardados > 0)
        {
            saida.Append(AlfabetoBase32[(acumulado << (5 - bitsGuardados)) & 0b11111]);
        }

        return saida.ToString();
    }
}
