using System.Security.Cryptography.X509Certificates;

namespace Biason.Agent.Bandeja;

public static class ConfiancaDoPortal
{
    public static bool ConfereComACaDoAgent(X509Certificate2 certificado, string nome, string? arquivoDaCa = null)
    {
        ArgumentNullException.ThrowIfNull(certificado);
        string arquivo = arquivoDaCa ?? Path.Combine(AppContext.BaseDirectory, "confianca", "portal-ca.pem");
        if (!File.Exists(arquivo))
        {
            return false;
        }

        X509Certificate2Collection cas = [];
        cas.ImportFromPemFile(arquivo);
        try
        {
            using var cadeia = new X509Chain();
            cadeia.ChainPolicy.TrustMode = X509ChainTrustMode.CustomRootTrust;
            cadeia.ChainPolicy.CustomTrustStore.AddRange(cas);
            cadeia.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
            return cadeia.Build(certificado) && certificado.MatchesHostname(nome);
        }
        finally
        {
            foreach (X509Certificate2 ca in cas)
            {
                ca.Dispose();
            }
        }
    }
}
