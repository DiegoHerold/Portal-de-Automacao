using System.Text.Json;
using System.Text.Json.Nodes;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace Biason.Agent.Bandeja;

internal sealed class ConsoleLocal : WebView2
{
    private const string Endereco = "https://console.portal-biason.example/index.html";
    private const string Host = "console.portal-biason.example";
    private string? _estadoEnviado;

    public static string Pasta => Path.Combine(AppContext.BaseDirectory, "console");

    public async Task<bool> AbrirAsync(Action<string> atender, Func<JsonObject, Task<JsonObject>> ler)
    {
        try
        {
            string pastaDosDados = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "janela");
            var ambiente = await CoreWebView2Environment.CreateAsync(userDataFolder: pastaDosDados);
            var opcoes = ambiente.CreateCoreWebView2ControllerOptions();
            opcoes.IsInPrivateModeEnabled = true;
            await EnsureCoreWebView2Async(ambiente, opcoes);
        }
        catch (Exception ex) when (ex is WebView2RuntimeNotFoundException or System.Runtime.InteropServices.COMException or InvalidOperationException)
        {
            return false;
        }

        var web = CoreWebView2;
        web.Settings.AreDevToolsEnabled = false;
        web.Settings.AreDefaultContextMenusEnabled = false;
        web.Settings.AreBrowserAcceleratorKeysEnabled = false;
        web.Settings.IsStatusBarEnabled = false;
        web.Settings.IsPasswordAutosaveEnabled = false;
        web.Settings.IsGeneralAutofillEnabled = false;
        web.SetVirtualHostNameToFolderMapping(Host, Pasta, CoreWebView2HostResourceAccessKind.Deny);
        web.NavigationStarting += (_, e) => e.Cancel = e.Uri != Endereco;
        web.FrameNavigationStarting += (_, e) => e.Cancel = true;
        web.NewWindowRequested += (_, e) => e.Handled = true;
        web.PermissionRequested += (_, e) => e.State = CoreWebView2PermissionState.Deny;
        web.WebMessageReceived += async (_, e) =>
        {
            if (e.Source != Endereco || web.Source != Endereco)
            {
                return;
            }

            switch (e.WebMessageAsJson)
            {
                case "\"estado\"":
                    _estadoEnviado = null;
                    atender("estado");
                    break;
                case "\"copiar_codigo\"":
                    atender("copiar_codigo");
                    break;
                default:
                    string json = e.WebMessageAsJson;
                    if (json.Length > 256 * 1024 || JsonNode.Parse(json) is not JsonObject pedido
                        || pedido["acao"] is not JsonValue acao || !acao.TryGetValue(out string? nome)
                        || nome is not ("listar" or "logs" or "parar" or "catalogo" or "entrar" or "codigo" or "sair" or "opcoes" or "windows"
                            or "catalogo_portal" or "historico_portal" or "formulario" or "itens" or "executar" or "recadastrar"
                            or "versoes_para_assinar" or "assinar_versao")
                        || pedido["consulta"] is not JsonValue valor || !valor.TryGetValue(out int consulta))
                    {
                        return;
                    }
                    // Reconstrói o pedido com os campos permitidos pelo console local.
                    JsonObject resposta = await ler(new JsonObject
                    {
                        ["acao"] = nome,
                        ["tentativa"] = pedido["tentativa"]?.DeepClone(),
                        ["antes"] = pedido["antes"]?.DeepClone(),
                        ["email"] = nome == "entrar" ? pedido["email"]?.DeepClone() : null,
                        ["senha"] = nome == "entrar" ? pedido["senha"]?.DeepClone() : null,
                        ["codigo"] = nome == "codigo" ? pedido["codigo"]?.DeepClone() : null,
                        ["automacao"] = nome is "formulario" or "itens" or "executar" ? pedido["automacao"]?.DeepClone() : null,
                        ["pular"] = nome == "itens" ? pedido["pular"]?.DeepClone() : null,
                        ["busca"] = nome == "itens" ? pedido["busca"]?.DeepClone() : null,
                        ["chaves"] = nome == "executar" ? pedido["chaves"]?.DeepClone() : null,
                        ["parametros"] = nome == "executar" ? pedido["parametros"]?.DeepClone() : null,
                        ["com_filiais"] = nome == "executar" ? pedido["com_filiais"]?.DeepClone() : null,
                        // Só o id da versão: o manifesto, a senha e a assinatura ficam na janela.
                        ["versao_id"] = nome == "assinar_versao" ? pedido["versao_id"]?.DeepClone() : null,
                    });
                    if (!IsDisposed && web.Source == Endereco)
                    {
                        resposta["consulta"] = consulta;
                        web.PostWebMessageAsJson(resposta.ToJsonString());
                    }
                    break;
            }
        };

        var carregou = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
        void AoCarregar(object? _, CoreWebView2NavigationCompletedEventArgs e)
        {
            web.NavigationCompleted -= AoCarregar;
            carregou.TrySetResult(e.IsSuccess && e.HttpStatusCode is >= 200 and < 300);
        }
        web.NavigationCompleted += AoCarregar;
        web.Navigate(Endereco);
        return await carregou.Task;
    }

    public void EnviarEstado(object estado)
    {
        if (CoreWebView2?.Source != Endereco)
        {
            return;
        }

        string json = JsonSerializer.Serialize(estado);
        if (json != _estadoEnviado)
        {
            CoreWebView2.PostWebMessageAsJson(json);
            _estadoEnviado = json;
        }
    }
}
