using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A página do Portal para esta máquina (<c>/janela/&lt;agent_id&gt;</c>, ADR-033/038) num WebView2, dentro da área de
/// trabalho. Tudo o que ela faz é pedido ao Portal com as permissões de quem entrou; a casca não controla o serviço.
/// <list type="bullet">
/// <item>só a origem do Portal: outra navegação é cancelada e janela nova não abre;</item>
/// <item>InPrivate: o login não fica guardado; fechar a janela encerra a sessão (a página sai sozinha com 15 min parada);</item>
/// <item>o certificado vale se o Windows confia nele ou se a cadeia fecha na CA do Portal fixada no Agent
/// (<c>confianca\portal-ca.pem</c>), para o mesmo nome; senão, a página não abre;</item>
/// <item>sem DevTools, sem menu de contexto do navegador e sem atalhos de navegador;</item>
/// <item>a página só pede à casca um catálogo fechado (<see cref="Pedidos"/>: as pastas locais), só da origem do Portal:
/// <c>chrome.webview.postMessage({id, pedido, dados})</c> → <c>{id, ok, dados | erro}</c>.</item>
/// </list>
/// </summary>
public sealed class PaginaDoPortal : UserControl
{
    private readonly WebView2 _web = new() { Dock = DockStyle.Fill };
    private readonly Label _aviso = new()
    {
        Dock = DockStyle.Fill,
        TextAlign = ContentAlignment.MiddleCenter,
        Padding = new Padding(24),
        Visible = false,
        Font = new Font("Segoe UI", 10.5F),
        ForeColor = Visual.Texto,
        BackColor = Visual.Fundo,
    };

    private Uri? _origem;
    private Uri? _pagina;

    public PaginaDoPortal()
    {
        Dock = DockStyle.Fill;
        BackColor = Visual.Fundo;
        Controls.Add(_web);
        Controls.Add(_aviso);
    }

    /// <summary>O título da página mudou (a área de trabalho mostra no título da janela).</summary>
    public event Action<string>? TituloMudou;

    /// <summary>Quem atende os pedidos da página (a área de trabalho). Pedido desconhecido: lance <see cref="InvalidOperationException"/>.</summary>
    [System.ComponentModel.DesignerSerializationVisibility(System.ComponentModel.DesignerSerializationVisibility.Hidden)]
    public Func<string, JsonObject, Task<JsonNode?>>? Pedidos { get; set; }

    public bool Aberta { get; private set; }

    public static string PastaDosDados => Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "janela");

    public static string ArquivoDaCa => Path.Combine(AppContext.BaseDirectory, "confianca", "portal-ca.pem");

    public async Task AbrirAsync(Uri portal, string agentId)
    {
        if (Aberta)
        {
            return;
        }

        Aberta = true;
        _origem = new Uri(portal.GetLeftPart(UriPartial.Authority));
        var pagina = new Uri(_origem, $"/janela/{Uri.EscapeDataString(agentId)}");
        _pagina = pagina;
        try
        {
            CoreWebView2Environment ambiente = await CoreWebView2Environment.CreateAsync(userDataFolder: PastaDosDados);
            CoreWebView2ControllerOptions opcoes = ambiente.CreateCoreWebView2ControllerOptions();
            opcoes.IsInPrivateModeEnabled = true;
            await _web.EnsureCoreWebView2Async(ambiente, opcoes);
        }
        catch (Exception ex) when (ex is WebView2RuntimeNotFoundException or System.Runtime.InteropServices.COMException or InvalidOperationException)
        {
            Avisar("Esta máquina não tem o componente do Windows que mostra o Portal aqui (WebView2). Use \"Abrir o Portal\" no menu do ícone.");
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
            if (Permitida(e.Uri) || LoginDaMicrosoft(e.Uri))
            {
                return;
            }

            if (DaOrigem(e.Uri))
            {
                // Outra tela do Portal: a janela é só das automações desta máquina. Volta para ela, sem aviso.
                e.Cancel = true;
                BeginInvoke(() => web.Navigate(pagina.ToString()));
                return;
            }

            e.Cancel = true;
            // Sem isto, o botão que levou para fora (ex.: o retorno da Microsoft num endereço que não é o do Portal) fica
            // girando sem explicação.
            string nome = Uri.TryCreate(e.Uri, UriKind.Absolute, out Uri? destino) ? destino.GetLeftPart(UriPartial.Authority) : "outro endereço";
            BeginInvoke(() => MessageBox.Show(
                FindForm(),
                $"A janela do Portal Biason só abre o Portal ({_origem?.GetLeftPart(UriPartial.Authority)}) e o login da Microsoft.\n\n"
                + $"{nome} não abre aqui. Se foi o login da Microsoft, entre com e-mail e senha, ou avise quem cuida do Portal: "
                + "o retorno da Microsoft precisa ser o endereço do Portal em HTTPS.",
                "Portal Biason",
                MessageBoxButtons.OK,
                MessageBoxIcon.Information));
        };
        web.FrameNavigationStarting += (_, e) =>
        {
            if (!Permitida(e.Uri) && !LoginDaMicrosoft(e.Uri))
            {
                e.Cancel = true;
            }
        };
        // O Portal troca de tela por dentro (o roteador do Next, sem navegação de verdade): o endereço muda sem passar
        // pelo NavigationStarting. Fora da janela desta máquina e do login, volta na hora.
        web.SourceChanged += (_, _) =>
        {
            if (!Permitida(web.Source) && !LoginDaMicrosoft(web.Source))
            {
                web.Navigate(pagina.ToString());
            }
        };
        web.NewWindowRequested += (_, e) =>
        {
            // Janela nova nunca abre; da janela desta máquina ou do login, abre no lugar.
            e.Handled = true;
            if (Permitida(e.Uri))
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
            TituloMudou?.Invoke(string.IsNullOrWhiteSpace(web.DocumentTitle) || web.DocumentTitle.Contains('/', StringComparison.Ordinal)
                ? ""
                : web.DocumentTitle);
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

            TituloMudou?.Invoke("sem conexão com o Portal");
            Avisar(e.WebErrorStatus is CoreWebView2WebErrorStatus.CertificateCommonNameIsIncorrect
                    or CoreWebView2WebErrorStatus.CertificateExpired or CoreWebView2WebErrorStatus.ClientCertificateContainsErrors
                    or CoreWebView2WebErrorStatus.CertificateRevoked or CoreWebView2WebErrorStatus.CertificateIsInvalid
                ? "O certificado do Portal não confere com o desta máquina. Avise quem cuida das máquinas."
                : "Não foi possível abrir o Portal agora. Confira a conexão e abra de novo.");
        };
        web.WebMessageReceived += async (_, e) => await AtenderAsync(e);
        web.Navigate(pagina.ToString());
    }

    private async Task AtenderAsync(CoreWebView2WebMessageReceivedEventArgs e)
    {
        if (!DaOrigem(e.Source) || Pedidos is null)
        {
            return; // só a página do Portal pede; de outro lugar, nem resposta
        }

        JsonObject? mensagem;
        try
        {
            mensagem = JsonNode.Parse(e.WebMessageAsJson) as JsonObject;
        }
        catch (JsonException)
        {
            return;
        }

        string? id = mensagem?["id"]?.GetValue<string>();
        string? pedido = mensagem?["pedido"]?.GetValue<string>();
        if (id is null || id.Length > 80 || pedido is null)
        {
            return;
        }

        var resposta = new JsonObject { ["id"] = id };
        try
        {
            resposta["dados"] = await Pedidos(pedido, mensagem!["dados"] as JsonObject ?? []);
            resposta["ok"] = true;
        }
        catch (Exception ex) when (ex is InvalidOperationException or IOException or UnauthorizedAccessException or FormatException or ArgumentException)
        {
            resposta["ok"] = false;
            resposta["erro"] = ex.Message;
        }
        catch (OperationCanceledException)
        {
            resposta["ok"] = false;
            resposta["erro"] = "O tempo para responder acabou. Tente de novo.";
        }

        _web.CoreWebView2?.PostWebMessageAsJson(resposta.ToJsonString());
    }

    /// <summary>
    /// O que a janela abre do Portal: a página desta máquina (<c>/janela/&lt;agent&gt;</c>) e o login (<c>/login</c>, o
    /// retorno da Microsoft em <c>/login/microsoft</c> e o retorno da API dela). Nenhuma outra tela: o resto do Portal é
    /// no navegador.
    /// </summary>
    private bool Permitida(string endereco) =>
        DaOrigem(endereco) && _pagina is not null && Uri.TryCreate(endereco, UriKind.Absolute, out Uri? url)
        && CaminhoPermitido(url.AbsolutePath, _pagina.AbsolutePath);

    public static bool CaminhoPermitido(string caminho, string daMaquina) =>
        string.Equals(caminho.TrimEnd('/'), daMaquina.TrimEnd('/'), StringComparison.Ordinal)
        || caminho is "/login" or "/login/microsoft" or "/api/v1/auth/microsoft/retorno";

    /// <summary>Só a mesma origem do Portal (esquema, nome e porta).</summary>
    private bool DaOrigem(string endereco) =>
        _origem is not null
        && Uri.TryCreate(endereco, UriKind.Absolute, out Uri? url)
        && url.Scheme == Uri.UriSchemeHttps
        && string.Equals(url.GetLeftPart(UriPartial.Authority), _origem.GetLeftPart(UriPartial.Authority), StringComparison.OrdinalIgnoreCase);

    /// <summary>
    /// As páginas do login da Microsoft (Entra ID), que o "Entrar com Microsoft" do Portal abre e de onde a Microsoft volta
    /// para o Portal. Só HTTPS e só estes nomes; elas não falam com a janela (os pedidos só valem da origem do Portal).
    /// </summary>
    public static bool LoginDaMicrosoft(string endereco) =>
        Uri.TryCreate(endereco, UriKind.Absolute, out Uri? url)
        && url.Scheme == Uri.UriSchemeHttps
        && url.IsDefaultPort
        && url.Host.ToLowerInvariant() is "login.microsoftonline.com" or "login.microsoft.com";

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

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            // InPrivate: o login some com o WebView2; nada da sessão fica em disco.
            _web.Dispose();
        }

        base.Dispose(disposing);
    }
}
