using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using Biason.Agent.Bandeja;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// A janela da máquina (ADR-033) só aceita o certificado do Portal que o Windows não conhece se a cadeia fechar na CA
/// fixada no Agent e o nome bater (a mesma regra do núcleo, S4).
/// </summary>
public sealed class PaginaDoPortalTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    public void Dispose() => _pasta.Dispose();

    [Theory]
    [InlineData("/janela/agt_1", true)]
    [InlineData("/janela/agt_1/", true)]
    [InlineData("/login", true)]
    [InlineData("/login/microsoft", true)]
    [InlineData("/api/v1/auth/microsoft/retorno", true)]
    [InlineData("/janela/agt_2", false)] // outra máquina
    [InlineData("/", false)] // o Painel
    [InlineData("/automations", false)]
    [InlineData("/execucoes/exe_1", false)]
    [InlineData("/esqueci-senha", false)]
    public void A_janela_so_abre_a_pagina_desta_maquina_e_o_login(string caminho, bool abre) =>
        Assert.Equal(abre, PaginaDoPortal.CaminhoPermitido(caminho, "/janela/agt_1"));

    [Theory]
    [InlineData("https://login.microsoftonline.com/abc/oauth2/v2.0/authorize?x=1", true)]
    [InlineData("https://LOGIN.microsoft.com/common/login", true)]
    [InlineData("http://login.microsoftonline.com/abc", false)]
    [InlineData("https://login.microsoftonline.com:8443/abc", false)]
    [InlineData("https://login.microsoftonline.com.exemplo.com/abc", false)]
    [InlineData("https://exemplo.com/?login.microsoftonline.com", false)]
    [InlineData("nada", false)]
    public void So_o_login_da_Microsoft_abre_alem_do_Portal(string endereco, bool abre) =>
        Assert.Equal(abre, PaginaDoPortal.LoginDaMicrosoft(endereco));

    [Fact]
    public void Certificado_do_portal_vale_so_pela_ca_fixada_e_para_o_mesmo_nome()
    {
        using ECDsa chaveDaCa = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var pedidoDaCa = new CertificateRequest("CN=CA de teste da janela", chaveDaCa, HashAlgorithmName.SHA256);
        pedidoDaCa.CertificateExtensions.Add(new X509BasicConstraintsExtension(true, false, 0, true));
        pedidoDaCa.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.KeyCertSign, true));
        using X509Certificate2 ca = pedidoDaCa.CreateSelfSigned(DateTimeOffset.UtcNow.AddDays(-1), DateTimeOffset.UtcNow.AddDays(30));

        using X509Certificate2 doPortal = Folha(ca, chaveDaCa, "portal.teste.invalid");
        using ECDsa outraChave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        using X509Certificate2 outraCa = new CertificateRequest("CN=Outra CA", outraChave, HashAlgorithmName.SHA256)
            .CreateSelfSigned(DateTimeOffset.UtcNow.AddDays(-1), DateTimeOffset.UtcNow.AddDays(30));
        using X509Certificate2 deOutraCa = Folha(outraCa, outraChave, "portal.teste.invalid");

        string arquivo = Path.Combine(_pasta.Caminho, "portal-ca.pem");
        File.WriteAllText(arquivo, ca.ExportCertificatePem());

        Assert.True(PaginaDoPortal.ConfereComACaDoAgent(doPortal, "portal.teste.invalid", arquivo));
        Assert.False(PaginaDoPortal.ConfereComACaDoAgent(doPortal, "outro.teste.invalid", arquivo));
        Assert.False(PaginaDoPortal.ConfereComACaDoAgent(deOutraCa, "portal.teste.invalid", arquivo));
        Assert.False(PaginaDoPortal.ConfereComACaDoAgent(doPortal, "portal.teste.invalid", Path.Combine(_pasta.Caminho, "nao-existe.pem")));
    }

    private static X509Certificate2 Folha(X509Certificate2 ca, ECDsa chaveDaCa, string nome)
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var pedido = new CertificateRequest($"CN={nome}", chave, HashAlgorithmName.SHA256);
        var nomes = new SubjectAlternativeNameBuilder();
        nomes.AddDnsName(nome);
        pedido.CertificateExtensions.Add(nomes.Build());
        pedido.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension([new Oid("1.3.6.1.5.5.7.3.1")], false));
        var generator = X509SignatureGenerator.CreateForECDsa(chaveDaCa);
        return pedido.Create(ca.SubjectName, generator, DateTimeOffset.UtcNow.AddHours(-1), DateTimeOffset.UtcNow.AddDays(10), RandomNumberGenerator.GetBytes(12));
    }
}
