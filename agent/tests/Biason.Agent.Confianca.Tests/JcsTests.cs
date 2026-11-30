using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Tests;

public class JcsTests
{
    public static TheoryData<string> CasosCanonicos => Vetores.Valores(Vetores.Release, "descricao", "jcs", "vetores");

    public static TheoryData<string> CasosRecusados => Vetores.Valores(Vetores.Release, "descricao", "jcs", "recusados");

    [Theory]
    [MemberData(nameof(CasosCanonicos))]
    public void Canonicaliza_como_o_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Release, "descricao", descricao, "jcs", "vetores");
        byte[] entrada = Encoding.UTF8.GetBytes(vetor.Texto("entrada"));

        byte[] canonico = Jcs.Canonicalizar(entrada);

        Assert.Equal(vetor.Texto("canonico"), Encoding.UTF8.GetString(canonico));
        Assert.Equal(vetor.Texto("sha256_hex"), Convert.ToHexStringLower(SHA256.HashData(canonico)));
        // Idempotente: o canônico lido de novo dá o mesmo canônico.
        Assert.Equal(canonico, Jcs.Canonicalizar(canonico));
    }

    [Theory]
    [MemberData(nameof(CasosRecusados))]
    public void Recusa_como_o_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Release, "descricao", descricao, "jcs", "recusados");
        byte[] entrada = Encoding.UTF8.GetBytes(vetor.Texto("entrada"));

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => Jcs.Canonicalizar(entrada));

        Assert.Equal(vetor.Texto("codigo"), recusa.Codigo.ParaContrato());
    }

    [Fact]
    public void Recusa_BOM()
    {
        byte[] comBom = [0xEF, 0xBB, 0xBF, .. "{\"a\":1}"u8];

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => Jcs.Canonicalizar(comBom));

        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }

    [Fact]
    public void Recusa_texto_que_nao_e_UTF8()
    {
        byte[] latin1 = [.. "{\"a\":\""u8, 0xE7, .. "\"}"u8];

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => Jcs.Canonicalizar(latin1));

        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }

    [Fact]
    public void Recusa_documento_acima_do_limite()
    {
        byte[] grande = Encoding.UTF8.GetBytes($"\"{new string('a', Limites.BytesDaDeclaracao)}\"");

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => JsonEstrito.Ler(grande, Limites.BytesDaDeclaracao));

        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }

    [Fact]
    public void Recusa_surrogate_solto_tambem_em_valor_montado_a_mao()
    {
        var objeto = new JsonObjeto(new Dictionary<string, ValorJson> { ["s"] = new JsonTexto("\ud800") });

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => Jcs.Canonicalizar(objeto));

        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }
}
