using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography.X509Certificates;

namespace Biason.Agent.Core.Portal;

/// <summary>
/// TLS com o Portal (plano, S4): só a CA informada vale (o repositório de certificados do Windows não entra), o nome do
/// servidor é conferido e nenhum erro de certificado é ignorado.
/// </summary>
public sealed class ConfiancaTls : IDisposable
{
    private readonly X509Certificate2Collection _cas;

    public ConfiancaTls(X509Certificate2Collection cas)
    {
        if (cas.Count == 0)
        {
            throw new ArgumentException("nenhuma CA no arquivo", nameof(cas));
        }

        _cas = cas;
    }

    public static ConfiancaTls LerArquivo(string arquivoPem)
    {
        var cas = new X509Certificate2Collection();
        cas.ImportFromPemFile(arquivoPem);
        return new ConfiancaTls(cas);
    }

    public SslClientAuthenticationOptions Opcoes()
    {
        return new SslClientAuthenticationOptions
        {
            EnabledSslProtocols = SslProtocols.Tls12 | SslProtocols.Tls13,
            CertificateRevocationCheckMode = X509RevocationMode.NoCheck,
            RemoteCertificateValidationCallback = Validar,
        };
    }

    /// <summary>Aceita só se o nome bate e a cadeia fecha numa das CAs informadas.</summary>
    public bool Validar(object remetente, X509Certificate? certificado, X509Chain? cadeiaDoSistema, SslPolicyErrors erros)
    {
        if (certificado is null)
        {
            return false;
        }

        // Nome errado ou certificado ausente nunca passa. O erro de cadeia é esperado (a CA interna não está no
        // repositório usado pelo SslStream, ou está mas não deve contar): a cadeia é refeita abaixo só com a CA fixada.
        if (erros.HasFlag(SslPolicyErrors.RemoteCertificateNameMismatch) || erros.HasFlag(SslPolicyErrors.RemoteCertificateNotAvailable))
        {
            return false;
        }

        using var cadeia = new X509Chain();
        cadeia.ChainPolicy.TrustMode = X509ChainTrustMode.CustomRootTrust;
        cadeia.ChainPolicy.CustomTrustStore.AddRange(_cas);
        cadeia.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
        cadeia.ChainPolicy.VerificationFlags = X509VerificationFlags.NoFlag;
        if (cadeiaDoSistema is not null)
        {
            foreach (X509ChainElement elemento in cadeiaDoSistema.ChainElements)
            {
                cadeia.ChainPolicy.ExtraStore.Add(elemento.Certificate);
            }
        }

        using var folha = new X509Certificate2(certificado);
        return cadeia.Build(folha);
    }

    public void Dispose()
    {
        foreach (X509Certificate2 ca in _cas)
        {
            ca.Dispose();
        }
    }
}
