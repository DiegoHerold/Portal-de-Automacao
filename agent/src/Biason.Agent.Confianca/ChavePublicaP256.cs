using System.Numerics;
using System.Security.Cryptography;
using System.Text;

namespace Biason.Agent.Confianca;

/// <summary>A chave não é uma chave pública ECDSA P-256 legível.</summary>
public sealed class ChaveInvalida : Exception
{
    public ChaveInvalida(string mensagem, Exception? causa = null)
        : base(mensagem, causa)
    {
    }
}

/// <summary>
/// Chave pública ECDSA P-256, guardada como o DER canônico da SubjectPublicKeyInfo (ponto não comprimido).
/// Serve à raiz, às chaves declaradas e ao código de conferência do cadastro.
/// </summary>
public sealed class ChavePublicaP256
{
    private const string OidDaP256 = "1.2.840.10045.3.1.7";
    private const int MaiorPem = 1024;
    private const int BytesDaAssinaturaP1363 = 64;

    private static readonly BigInteger OrdemDaCurva = new(
        Convert.FromHexString("FFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551"),
        isUnsigned: true,
        isBigEndian: true);

    private readonly byte[] _spkiDer;

    private ChavePublicaP256(byte[] spkiDer)
    {
        _spkiDer = spkiDer;
        string sha256 = Convert.ToHexStringLower(SHA256.HashData(spkiDer));
        KeyId = sha256[..16];
    }

    /// <summary>DER da SubjectPublicKeyInfo, como <c>ExportSubjectPublicKeyInfo()</c> devolve.</summary>
    public ReadOnlyMemory<byte> SpkiDer => _spkiDer;

    /// <summary>16 primeiros hex de SHA-256 do DER. Não depende do texto do PEM (LF ou CRLF) nem do nome no Key Vault.</summary>
    public string KeyId { get; }

    /// <summary>Lê um PEM <c>PUBLIC KEY</c> (SubjectPublicKeyInfo). Outro tipo, outra curva ou texto ilegível: <see cref="ChaveInvalida"/>.</summary>
    public static ChavePublicaP256 LerPem(string pem)
    {
        ArgumentNullException.ThrowIfNull(pem);
        if (string.IsNullOrWhiteSpace(pem) || pem.Length > MaiorPem || !Ascii.IsValid(pem))
        {
            throw new ChaveInvalida("chave pública ausente, grande demais ou com caractere que não é ASCII");
        }

        if (!PemEncoding.TryFind(pem, out PemFields campos))
        {
            throw new ChaveInvalida("a chave pública não está em PEM");
        }

        if (pem[campos.Label] != "PUBLIC KEY")
        {
            throw new ChaveInvalida($"PEM de {pem[campos.Label]}, esperado PUBLIC KEY");
        }

        byte[] der = Convert.FromBase64String(pem[campos.Base64Data]);
        return LerSpkiDer(der);
    }

    public static ChavePublicaP256 LerSpkiDer(ReadOnlySpan<byte> spkiDer)
    {
        using ECDsa chave = ECDsa.Create();
        try
        {
            chave.ImportSubjectPublicKeyInfo(spkiDer, out int bytesLidos);
            if (bytesLidos != spkiDer.Length)
            {
                throw new ChaveInvalida("bytes sobrando depois da chave pública");
            }
        }
        catch (CryptographicException erro)
        {
            throw new ChaveInvalida("não é uma chave pública ECDSA legível", erro);
        }

        return DaChave(chave);
    }

    /// <summary>A parte pública de uma chave ECDSA já aberta (por exemplo, a do TPM, no cadastro).</summary>
    public static ChavePublicaP256 DaChave(ECDsa chave)
    {
        ArgumentNullException.ThrowIfNull(chave);
        ECParameters parametros = chave.ExportParameters(includePrivateParameters: false);
        if (parametros.Curve.Oid?.Value != OidDaP256)
        {
            throw new ChaveInvalida("a chave precisa ser ECDSA P-256");
        }

        return new ChavePublicaP256(chave.ExportSubjectPublicKeyInfo());
    }

    /// <summary>
    /// ES256 sobre os dados: assinatura IEEE P1363 (<c>r||s</c>, 64 bytes) em base64url sem padding, como o
    /// Key Vault devolve. DER, padding, base64 padrão, outro tamanho ou r/s fora de (0, n): não confere.
    /// <c>s</c> alto também confere (não se exige s baixo).
    /// </summary>
    public bool AssinaturaEs256Confere(ReadOnlySpan<byte> dados, string assinaturaBase64Url)
    {
        ArgumentNullException.ThrowIfNull(assinaturaBase64Url);
        if (!Base64UrlEstrito.TentarDecodificar(assinaturaBase64Url, out byte[] assinatura))
        {
            return false;
        }

        if (assinatura.Length != BytesDaAssinaturaP1363)
        {
            return false;
        }

        bool rDentroDaCurva = DentroDaOrdem(assinatura.AsSpan(0, 32));
        bool sDentroDaCurva = DentroDaOrdem(assinatura.AsSpan(32, 32));
        if (!rDentroDaCurva || !sDentroDaCurva)
        {
            return false;
        }

        using ECDsa chave = ECDsa.Create();
        chave.ImportSubjectPublicKeyInfo(_spkiDer, out _);
        return chave.VerifyData(dados, assinatura, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
    }

    private static bool DentroDaOrdem(ReadOnlySpan<byte> numeroBigEndian)
    {
        var numero = new BigInteger(numeroBigEndian, isUnsigned: true, isBigEndian: true);
        return numero > BigInteger.Zero && numero < OrdemDaCurva;
    }
}
