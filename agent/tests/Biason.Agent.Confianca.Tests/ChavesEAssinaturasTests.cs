using System.Buffers.Text;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Tests;

public class KeyIdTests
{
    public static TheoryData<string> Casos => Vetores.Valores(Vetores.Release, "descricao", "key_id", "vetores");

    [Theory]
    [MemberData(nameof(Casos))]
    public void Key_id_e_o_do_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Release, "descricao", descricao, "key_id", "vetores");

        ChavePublicaP256 chave = ChavePublicaP256.LerPem(vetor.Texto("chave_publica"));

        Assert.Equal(vetor.Texto("key_id"), chave.KeyId);
        Assert.Equal(vetor.Texto("spki_der_sha256_hex"), Convert.ToHexStringLower(SHA256.HashData(chave.SpkiDer.Span)));
    }

    [Fact]
    public void Recusa_chave_que_nao_e_P256()
    {
        using ECDsa p384 = ECDsa.Create(ECCurve.NamedCurves.nistP384);

        Assert.Throws<ChaveInvalida>(() => ChavePublicaP256.LerPem(p384.ExportSubjectPublicKeyInfoPem()));
    }

    [Fact]
    public void Recusa_chave_privada_no_lugar_da_publica()
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);

        Assert.Throws<ChaveInvalida>(() => ChavePublicaP256.LerPem(chave.ExportPkcs8PrivateKeyPem()));
    }
}

public class AssinaturaTests
{
    private static JsonElement Secao => Vetores.Release.GetProperty("assinatura");

    public static TheoryData<string> Casos => Vetores.Valores(Vetores.Release, "descricao", "assinatura", "vetores");

    [Fact]
    public void Digest_do_documento_e_o_do_vetor()
    {
        byte[] jcs = Jcs.Canonicalizar(Secao.GetProperty("documento").BytesDoJson());
        byte[] digest = SHA256.HashData(jcs);

        Assert.Equal(Secao.Texto("documento_jcs"), Encoding.UTF8.GetString(jcs));
        Assert.Equal(Secao.Texto("digest_sha256_hex"), Convert.ToHexStringLower(digest));
        Assert.Equal(Secao.Texto("digest_base64url"), Base64Url.EncodeToString(digest));
    }

    [Theory]
    [MemberData(nameof(Casos))]
    public void Assinatura_confere_como_o_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Release, "descricao", descricao, "assinatura", "vetores");
        ChavePublicaP256 chave = ChavePublicaP256.LerPem(Secao.Texto("chave_publica"));
        byte[] documento = Jcs.Canonicalizar(Secao.GetProperty("documento").BytesDoJson());
        byte[] alterado = Jcs.Canonicalizar(Secao.GetProperty("documento_alterado").BytesDoJson());
        string assinatura = vetor.Texto("assinatura");

        Assert.Equal(vetor.GetProperty("valida").GetBoolean(), chave.AssinaturaEs256Confere(documento, assinatura));
        // Nenhuma vale para o documento alterado.
        Assert.False(chave.AssinaturaEs256Confere(alterado, assinatura));
    }
}

public class VersaoTests
{
    public static TheoryData<string, string, int> Comparacoes
    {
        get
        {
            var comparacoes = new TheoryData<string, string, int>();
            foreach (JsonElement vetor in Vetores.Itens(Vetores.Release, "versoes", "vetores"))
            {
                comparacoes.Add(vetor.Texto("a"), vetor.Texto("b"), vetor.GetProperty("comparacao").GetInt32());
            }

            return comparacoes;
        }
    }

    public static TheoryData<string> Invalidas => new(
        Vetores.Itens(Vetores.Release, "versoes", "invalidas").Select(versao => versao.GetString()!));

    [Theory]
    [MemberData(nameof(Comparacoes))]
    public void Compara_pela_precedencia_do_SemVer(string a, string b, int comparacao)
    {
        Assert.Equal(comparacao, VersaoSemVer.Comparar(a, b));
        Assert.Equal(-comparacao, VersaoSemVer.Comparar(b, a));
    }

    [Theory]
    [MemberData(nameof(Invalidas))]
    public void Recusa_versao_fora_do_SemVer(string versao)
    {
        Assert.False(VersaoSemVer.EhValida(versao));
        Assert.Throws<FormatException>(() => VersaoSemVer.Comparar(versao, "1.0.0"));
    }
}
