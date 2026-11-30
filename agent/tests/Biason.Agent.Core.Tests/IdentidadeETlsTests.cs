using System.Net.Security;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Confianca.Cadastro;
using Biason.Agent.Core.Identidade;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Tests;

public sealed class IdentidadeTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;

    public IdentidadeTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
    }

    [Fact]
    public void Chave_em_software_volta_a_mesma_e_assina_em_DER_o_que_o_Portal_confere()
    {
        string estado = Path.Combine(_pasta.Caminho, "estado");
        string codigo;
        string installation;
        using (IdentidadeLocal primeira = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro))
        {
            Assert.False(primeira.Chave.NoTpm);
            codigo = primeira.Chave.CodigoDeConferencia;
            installation = primeira.Estado.InstallationId;
            Assert.Matches("^[A-Z2-7]{5}-[A-Z2-7]{5}$", codigo);
            Assert.Equal(CodigoDeConferencia.Calcular(ChavePublicaP256.LerPem(primeira.Chave.PemPublica)), codigo);
            primeira.GuardarCadastro(new Cadastro { AgentId = "agt_x", EnrollmentId = "enr_y" });
        }

        // A privada nunca aparece em claro no disco.
        byte[] arquivo = File.ReadAllBytes(Path.Combine(estado, IdentidadeLocal.ArquivoDaChaveEmSoftware));
        Assert.DoesNotContain("PRIVATE", Encoding.ASCII.GetString(arquivo), StringComparison.Ordinal);

        using IdentidadeLocal segunda = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro);
        Assert.False(segunda.Recriada);
        Assert.Equal(codigo, segunda.Chave.CodigoDeConferencia);
        Assert.Equal(installation, segunda.Estado.InstallationId);
        Assert.Equal("agt_x", segunda.Estado.Cadastro!.AgentId);

        string assinatura = segunda.Chave.AssinarDesafio("agt_x", "agi_1", "chl_1", "nonce-de-teste-123");
        using ECDsa publica = ECDsa.Create();
        publica.ImportFromPem(segunda.Chave.PemPublica);
        byte[] mensagem = MensagemAssinada.MontarBytes("agt_x", "agi_1", "chl_1", "nonce-de-teste-123");
        Assert.True(publica.VerifyData(mensagem, Convert.FromBase64String(assinatura), HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence));
    }

    [Fact]
    public void Chave_que_nao_abre_vira_identidade_nova_sem_o_cadastro_antigo()
    {
        string estado = Path.Combine(_pasta.Caminho, "estado");
        string codigo;
        using (IdentidadeLocal primeira = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro))
        {
            codigo = primeira.Chave.CodigoDeConferencia;
            primeira.GuardarCadastro(new Cadastro { AgentId = "agt_x", EnrollmentId = "enr_y" });
        }

        // O arquivo da chave estragado (como um disco copiado sem a chave do TPM).
        File.WriteAllBytes(Path.Combine(estado, IdentidadeLocal.ArquivoDaChaveEmSoftware), [1, 2, 3]);
        using IdentidadeLocal nova = IdentidadeLocal.CarregarOuCriar(estado, ModoDaIdentidade.Software, _registro);
        Assert.True(nova.Recriada);
        Assert.NotEqual(codigo, nova.Chave.CodigoDeConferencia);
        Assert.Null(nova.Estado.Cadastro);
    }

    [Fact]
    public void Chave_no_TPM_quando_ha_TPM()
    {
        string nome = $"BiasonAgent-teste-{Guid.NewGuid():N}";
        ChaveNoTpm chave;
        try
        {
            chave = ChaveNoTpm.Criar(nome, _ => { });
        }
        catch (CryptographicException)
        {
            return; // máquina sem TPM: o caminho da identidade fraca é o teste de cima
        }

        try
        {
            Assert.True(chave.NoTpm);
            string codigo = chave.CodigoDeConferencia;
            using ChaveNoTpm? reaberta = ChaveNoTpm.Abrir(nome, chave.DeMaquina);
            Assert.NotNull(reaberta);
            Assert.Equal(codigo, reaberta.CodigoDeConferencia);
        }
        finally
        {
            chave.Dispose();
            Assert.True(ChaveNoTpm.Apagar(nome, chave.DeMaquina));
            Assert.Null(ChaveNoTpm.Abrir(nome, chave.DeMaquina));
        }
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }
}

public sealed class ConfiancaTlsTests
{
    [Fact]
    public void So_vale_a_CA_fixada_e_o_nome_certo()
    {
        using X509Certificate2 ca = CriarCa("CA interna de teste");
        using X509Certificate2 outraCa = CriarCa("Outra CA");
        using X509Certificate2 doPortal = CriarFolha(ca, "portal.teste");
        using X509Certificate2 deOutraCa = CriarFolha(outraCa, "portal.teste");
        using var confianca = new ConfiancaTls([X509CertificateLoader.LoadCertificate(ca.RawData)]);

        Assert.True(confianca.Validar(this, doPortal, null, SslPolicyErrors.RemoteCertificateChainErrors));
        Assert.False(confianca.Validar(this, deOutraCa, null, SslPolicyErrors.RemoteCertificateChainErrors));
        Assert.False(confianca.Validar(this, doPortal, null, SslPolicyErrors.RemoteCertificateNameMismatch));
        Assert.False(confianca.Validar(this, null, null, SslPolicyErrors.RemoteCertificateNotAvailable));
    }

    private static X509Certificate2 CriarCa(string nome)
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var pedido = new CertificateRequest($"CN={nome}", chave, HashAlgorithmName.SHA256);
        pedido.CertificateExtensions.Add(new X509BasicConstraintsExtension(true, false, 0, true));
        pedido.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.KeyCertSign | X509KeyUsageFlags.CrlSign, true));
        return pedido.CreateSelfSigned(DateTimeOffset.UtcNow.AddDays(-1), DateTimeOffset.UtcNow.AddYears(1));
    }

    private static X509Certificate2 CriarFolha(X509Certificate2 ca, string nome)
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var pedido = new CertificateRequest($"CN={nome}", chave, HashAlgorithmName.SHA256);
        var nomes = new SubjectAlternativeNameBuilder();
        nomes.AddDnsName(nome);
        pedido.CertificateExtensions.Add(nomes.Build());
        pedido.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension([new Oid("1.3.6.1.5.5.7.3.1")], false));
        byte[] serie = RandomNumberGenerator.GetBytes(8);
        return pedido.Create(ca, DateTimeOffset.UtcNow.AddDays(-1), DateTimeOffset.UtcNow.AddDays(30), serie);
    }
}
