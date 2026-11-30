using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Biason.Agent.Confianca.Cadastro;

namespace Biason.Agent.Confianca.Tests;

public class CadastroTests
{
    public static TheoryData<string> CasosDoCodigo => Vetores.Valores(Vetores.Cadastro, "descricao", "codigo_de_conferencia", "vetores");

    public static TheoryData<string> CasosDaMensagem => Vetores.Valores(Vetores.Cadastro, "descricao", "mensagem_assinada", "vetores");

    public static TheoryData<string> CasosDaAssinatura => Vetores.Valores(Vetores.Cadastro, "descricao", "assinaturas", "vetores");

    [Fact]
    public void Prefixos_sao_os_do_contrato()
    {
        Assert.Equal(CodigoDeConferencia.Prefixo, Vetores.Cadastro.GetProperty("codigo_de_conferencia").Texto("prefixo"));
        Assert.StartsWith(MensagemAssinada.Prefixo + "|", Vetores.Cadastro.GetProperty("mensagem_assinada").Texto("formula"));
    }

    [Theory]
    [MemberData(nameof(CasosDoCodigo))]
    public void Codigo_de_conferencia_e_o_do_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Cadastro, "descricao", descricao, "codigo_de_conferencia", "vetores");
        ChavePublicaP256 chave = ChavePublicaP256.LerPem(vetor.Texto("public_key_pem"));

        Assert.Equal(vetor.Texto("sha256_hex"), Convert.ToHexStringLower(CodigoDeConferencia.Resumo(chave)));
        Assert.Equal(vetor.Texto("codigo"), CodigoDeConferencia.Calcular(chave));
    }

    [Fact]
    public void Codigo_da_chave_aberta_e_o_mesmo_do_PEM()
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);

        string daChave = CodigoDeConferencia.Calcular(ChavePublicaP256.DaChave(chave));
        string doPem = CodigoDeConferencia.Calcular(ChavePublicaP256.LerPem(chave.ExportSubjectPublicKeyInfoPem()));

        Assert.Equal(doPem, daChave);
        Assert.Matches("^[A-Z2-7]{5}-[A-Z2-7]{5}$", daChave);
    }

    [Theory]
    [MemberData(nameof(CasosDaMensagem))]
    public void Mensagem_assinada_e_a_do_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Cadastro, "descricao", descricao, "mensagem_assinada", "vetores");

        byte[] mensagem = MensagemAssinada.MontarBytes(
            vetor.Texto("agent_id"),
            vetor.Texto("agent_instance_id"),
            vetor.Texto("challenge_id"),
            vetor.Texto("nonce"));

        Assert.Equal(Encoding.UTF8.GetBytes(vetor.Texto("mensagem")), mensagem);
    }

    [Fact]
    public void Mensagem_recusa_campo_com_barra_vertical()
    {
        Assert.Throws<ArgumentException>(() => MensagemAssinada.Montar("agt_a|b", "agi_x", "chl_y", "nonce"));
        Assert.Throws<ArgumentException>(() => MensagemAssinada.Montar("agt_a", "", "chl_y", "nonce"));
    }

    /// <summary>
    /// A assinatura do cadastro é DER (<c>Rfc3279DerSequence</c>), não P1363: os vetores conferem assim no .NET,
    /// que é como o Agent vai assinar na Fase 3.
    /// </summary>
    [Theory]
    [MemberData(nameof(CasosDaAssinatura))]
    public void Assinatura_DER_do_cadastro_confere_como_o_vetor(string descricao)
    {
        JsonElement vetor = Vetores.Item(Vetores.Cadastro, "descricao", descricao, "assinaturas", "vetores");
        ChavePublicaP256 chave = ChavePublicaP256.LerPem(vetor.Texto("public_key_pem"));
        byte[] mensagem = Encoding.UTF8.GetBytes(vetor.Texto("mensagem"));
        byte[] assinatura = Convert.FromBase64String(vetor.Texto("assinatura_base64"));

        using ECDsa ecdsa = ECDsa.Create();
        ecdsa.ImportSubjectPublicKeyInfo(chave.SpkiDer.Span, out _);
        bool confere = ecdsa.VerifyData(mensagem, assinatura, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);

        Assert.Equal(vetor.GetProperty("valida").GetBoolean(), confere);
    }
}
