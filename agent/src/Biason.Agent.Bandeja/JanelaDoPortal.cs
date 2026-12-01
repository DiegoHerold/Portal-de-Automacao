using System.Security.Cryptography.X509Certificates;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela da máquina (ADR-033, plano seção 10.1): a página compacta do Portal (<c>/janela/&lt;agent_id&gt;</c>) num
/// WebView2, com o login do Portal. Tudo o que ela faz é pedido ao Portal com as permissões de quem entrou; a casca
/// não controla o serviço e não expõe nada à página.
/// <list type="bullet">
/// <item>só a origem do Portal: outra navegação é cancelada e janela nova não abre;</item>
/// <item>InPrivate: o login não fica guardado; fechar a janela encerra a sessão (a página sai sozinha com 15 min parada);</item>
/// <item>o certificado vale se o Windows confia nele ou se a cadeia fecha na CA do Portal fixada no Agent
/// (<c>confianca\portal-ca.pem</c>), para o mesmo nome; senão, a página não abre;</item>
/// <item>sem DevTools, sem menu de contexto do navegador e sem atalhos de navegador.</item>
/// </list>
/// </summary>
public sealed class JanelaDoPortal : Form
{
    private readonly Uri _origem;
    private readonly Uri _pagina;
    private readonly WebView2 _web = new() { Dock = DockStyle.Fill };
    private readonly Label _aviso = new()
    {
        Dock = DockStyle.Fill,
        TextAlign = ContentAlignment.MiddleCenter,
        Padding = new Padding(24),
        Visible = false,
        Font = new Font("Segoe UI", 10.5F),
        ForeColor = Visual.Texto,
    };

    public JanelaDoPortal(Uri portal, string agentId)
    {
        _origem = new Uri(portal.GetLeftPart(UriPartial.Authority));
        _pagina = new Uri(_origem, $"/janela/{Uri.EscapeDataString(agentId)}");
        Text = "Portal Biason · esta máquina";
        Icon = Visual.IconeDo(Sinal.Ok);
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        StartPosition = FormStartPosition.Manual;
        MinimumSize = new Size(380, 520);
        ClientSize = new Size(440, 760);
        BackColor = Visual.Fundo;
        Rectangle area = Screen.PrimaryScreen?.WorkingArea ?? new Rectangle(0, 0, 1280, 800);
        Location = new Point(area.Right - Width - 12, Math.Max(area.Top, area.Bottom - Height - 12));
        Controls.Add(_web);
        Controls.Add(_aviso);
        Shown += async (_, _) => await AbrirAsync();
    }

    public static string PastaDosDados => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "janela");

    public static string ArquivoDaCa => Path.Combine(AppContext.BaseDirectory, "confianca", "portal-ca.pem");

    private async Task AbrirAsync()
    {
        try
        {
            CoreWebView2Environment ambiente = await CoreWebView2Environment.CreateAsync(userDataFolder: PastaDosDados);
            CoreWebView2ControllerOptions opcoes = ambiente.CreateCoreWebView2ControllerOptions();
            opcoes.IsInPrivateModeEnabled = true;
            await _web.EnsureCoreWebView2Async(ambiente, opcoes);
        }
        catch (Exception ex) when (ex is WebView2RuntimeNotFoundException or System.Runtime.InteropServices.COMException or InvalidOperationException)
        {
            Avisar("Esta máquina não tem o componente do Windows que mostra o Portal aqui (WebView2). Use \"Abrir o Portal\".");
            return;
        }

        CoreWebView2 web = _web.CoreWebView2;
        web.Settings.AreDevToolsEnabled = false;
        web.Settings.AreDefaultContextMenusEnabled = false;
        web.Settings.AreBrowserAcceleratorKeysEnabled = false;
        web.Settings.IsStatusBarEnabled = false;
        web.Settings.IsGeneralAutofillEnabled = false;
        web.Settings.IsPasswordAutosaveEnabled = false;
        web.NavigationStarting += (_, e) =>
        {
            if (!DaOrigem(e.Uri))
            {
                e.Cancel = true;
            }
        };
        web.FrameNavigationStarting += (_, e) =>
        {
            if (!DaOrigem(e.Uri))
            {
                e.Cancel = true;
            }
        };
        web.NewWindowRequested += (_, e) =>
        {
            e.Handled = true;
            if (DaOrigem(e.Uri))
            {
                web.Navigate(e.Uri);
            }
        };
        web.ServerCertificateErrorDetected += (_, e) =>
        {
            e.Action = DaOrigem(e.RequestUri) && ConfereComACaDoAgent(e.ServerCertificate.ToX509Certificate2(), _origem.Host)
                ? CoreWebView2ServerCertificateErrorAction.AlwaysAllow
                : CoreWebView2ServerCertificateErrorAction.Cancel;
        };
        web.DocumentTitleChanged += (_, _) =>
            // Sem título, o WebView2 mostra o endereço: aí fica o nome da janela.
            Text = string.IsNullOrWhiteSpace(web.DocumentTitle) || web.DocumentTitle.Contains('/', StringComparison.Ordinal)
                ? "Portal Biason · esta máquina"
                : $"Portal Biason · {web.DocumentTitle}";
        web.NavigationCompleted += (_, e) =>
        {
            if (e.IsSuccess)
            {
                _aviso.Visible = false;
                return;
            }

            if (e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled || e.HttpStatusCode > 0)
            {
                // Cancelada aqui (fora da origem), ou o Portal respondeu (mesmo com erro): a página dele diz o que houve.
                return;
            }

            Text = "Portal Biason · sem conexão com o Portal";
            Avisar(e.WebErrorStatus is CoreWebView2WebErrorStatus.CertificateCommonNameIsIncorrect
                    or CoreWebView2WebErrorStatus.CertificateExpired or CoreWebView2WebErrorStatus.ClientCertificateContainsErrors
                    or CoreWebView2WebErrorStatus.CertificateRevoked or CoreWebView2WebErrorStatus.CertificateIsInvalid
                ? "O certificado do Portal não confere com o desta máquina. Avise quem cuida das máquinas."
                : "Não foi possível abrir o Portal agora. Confira a conexão e abra de novo.");
        };
        web.Navigate(_pagina.ToString());
    }

    /// <summary>Só a mesma origem do Portal (esquema, nome e porta).</summary>
    private bool DaOrigem(string endereco) =>
        Uri.TryCreate(endereco, UriKind.Absolute, out Uri? url)
        && url.Scheme == Uri.UriSchemeHttps
        && string.Equals(url.GetLeftPart(UriPartial.Authority), _origem.GetLeftPart(UriPartial.Authority), StringComparison.OrdinalIgnoreCase);

    /// <summary>
    /// A cadeia fecha na CA do Portal que veio no instalador (a mesma em que o núcleo confia) e o certificado é para este
    /// nome. Sem o arquivo da CA, não aceita.
    /// </summary>
    public static bool ConfereComACaDoAgent(X509Certificate2 certificado, string nome, string? arquivoDaCa = null)
    {
        ArgumentNullException.ThrowIfNull(certificado);
        string arquivo = arquivoDaCa ?? ArquivoDaCa;
        if (!File.Exists(arquivo))
        {
            return false;
        }

        X509Certificate2Collection cas = [];
        cas.ImportFromPemFile(arquivo);
        using var cadeia = new X509Chain();
        cadeia.ChainPolicy.TrustMode = X509ChainTrustMode.CustomRootTrust;
        cadeia.ChainPolicy.CustomTrustStore.AddRange(cas);
        cadeia.ChainPolicy.RevocationMode = X509RevocationMode.NoCheck;
        return cadeia.Build(certificado) && certificado.MatchesHostname(nome);
    }

    private void Avisar(string texto)
    {
        _aviso.Text = texto;
        _aviso.Visible = true;
        _aviso.BringToFront();
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        // InPrivate: o login some com o WebView2; nada da sessão fica em disco.
        _web.Dispose();
        base.OnFormClosed(e);
    }
}
