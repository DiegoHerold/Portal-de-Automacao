using Microsoft.Identity.Client;
using Microsoft.Identity.Client.Broker;

namespace Biason.Agent.Bandeja;

/// <summary>
/// O login Microsoft da janela (Fase 5c, ADR-041), pelo registro de aplicativo público "Portal Biason (Agent)": pela
/// <b>conta do Windows</b> (o gerenciador de contas do próprio Windows, WAM: primeiro em silêncio com a conta já
/// conectada, depois a caixa do Windows) ou <b>pelo navegador</b> do sistema (volta por <c>http://localhost</c>). Devolve
/// só o <c>id_token</c>, que a página entrega ao Portal; o Portal confere tudo e abre a sessão só desta máquina. A janela
/// não guarda token nenhum (o cache da biblioteca fica na memória e some com ela).
/// </summary>
public static class EntrarComMicrosoft
{
    /// <summary>O mínimo: a identidade (<c>openid profile email</c> vêm junto).</summary>
    private static readonly string[] Escopos = ["User.Read"];

    /// <summary><c>null</c>: a pessoa fechou a caixa (cancelou).</summary>
    public static async Task<string?> EntrarAsync(string tenant, string clientId, bool pelaContaDoWindows, IntPtr janela, CancellationToken cancelar)
    {
        if (!Guid.TryParse(tenant, out _) || !Guid.TryParse(clientId, out _))
        {
            throw new InvalidOperationException("O Portal não mandou o registro do Agent para entrar com a Microsoft.");
        }

        PublicClientApplicationBuilder construtor = PublicClientApplicationBuilder.Create(clientId)
            .WithAuthority(AzureCloudInstance.AzurePublic, tenant)
            .WithParentActivityOrWindow(() => janela);
        construtor = pelaContaDoWindows
            ? construtor.WithBroker(new BrokerOptions(BrokerOptions.OperatingSystems.Windows) { Title = "Portal Biason" })
            : construtor.WithRedirectUri("http://localhost");
        IPublicClientApplication app = construtor.Build();
        try
        {
            AuthenticationResult resultado;
            if (pelaContaDoWindows)
            {
                try
                {
                    resultado = await app.AcquireTokenSilent(Escopos, PublicClientApplication.OperatingSystemAccount).ExecuteAsync(cancelar);
                }
                catch (MsalUiRequiredException)
                {
                    resultado = await app.AcquireTokenInteractive(Escopos).WithParentActivityOrWindow(janela).ExecuteAsync(cancelar);
                }
            }
            else
            {
                resultado = await app.AcquireTokenInteractive(Escopos)
                    .WithUseEmbeddedWebView(false)
                    .WithPrompt(Prompt.SelectAccount)
                    .WithSystemWebViewOptions(new SystemWebViewOptions
                    {
                        HtmlMessageSuccess = "<html><body style=\"font-family:Arial;padding:40px\"><h2>Pronto</h2><p>Volte para a janela do Portal Biason.</p></body></html>",
                        HtmlMessageError = "<html><body style=\"font-family:Arial;padding:40px\"><h2>Não deu para entrar</h2><p>Volte para a janela do Portal Biason e tente de novo.</p></body></html>",
                    })
                    .ExecuteAsync(cancelar);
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
