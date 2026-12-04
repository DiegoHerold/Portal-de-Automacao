using Microsoft.Identity.Client;
using Microsoft.Identity.Client.Broker;

namespace Biason.Agent.Bandeja;

/// <summary>
/// O login Microsoft da janela (Fase 5c, ADR-041), pelo registro de aplicativo público "Portal Biason (Agent)": pela
/// <b>conta do Windows</b> pelo gerenciador de contas do Windows (WAM). A casca troca a
/// identidade por uma sessão da máquina pela API do Portal.
/// </summary>
public static class EntrarComMicrosoft
{
    /// <summary>O mínimo: a identidade (<c>openid profile email</c> vêm junto).</summary>
    private static readonly string[] Escopos = ["User.Read"];

    /// <summary><c>null</c>: a pessoa fechou a caixa (cancelou).</summary>
    public static async Task<string?> EntrarAsync(string tenant, string clientId, IntPtr janela, CancellationToken cancelar)
    {
        if (!Guid.TryParse(tenant, out _) || !Guid.TryParse(clientId, out _))
        {
            throw new InvalidOperationException("O Portal não mandou o registro do Agent para entrar com a Microsoft.");
        }

        PublicClientApplicationBuilder construtor = PublicClientApplicationBuilder.Create(clientId)
            .WithAuthority(AzureCloudInstance.AzurePublic, tenant)
            .WithParentActivityOrWindow(() => janela)
            .WithBroker(new BrokerOptions(BrokerOptions.OperatingSystems.Windows) { Title = "Portal Biason" });
        IPublicClientApplication app = construtor.Build();
        try
        {
            AuthenticationResult resultado;
            try
            {
                resultado = await app.AcquireTokenSilent(Escopos, PublicClientApplication.OperatingSystemAccount).ExecuteAsync(cancelar);
            }
            catch (MsalUiRequiredException)
            {
                resultado = await app.AcquireTokenInteractive(Escopos).WithParentActivityOrWindow(janela).ExecuteAsync(cancelar);
            }

            return resultado.IdToken ?? throw new InvalidOperationException("A Microsoft não devolveu a identidade.");
        }
        catch (MsalClientException ex) when (ex.ErrorCode is MsalError.AuthenticationCanceledError or "access_denied")
        {
            return null;
        }
        catch (MsalException ex)
        {
            throw new InvalidOperationException($"Não deu para entrar com a Microsoft: {ex.Message}", ex);
        }
    }
}
