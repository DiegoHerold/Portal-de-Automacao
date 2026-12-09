using System.Net.Http;
using System.Net.Http.Json;
using System.Security.Cryptography.X509Certificates;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>A sessão da máquina fica na casca. O documento local recebe somente o estado da operação.</summary>
internal sealed class AcessoDoConsole
{
    private readonly SemaphoreSlim _trava = new(1);
    private string? _maquina;
    private string? _token;
    private string? _desafio;
    private DateTimeOffset _tentarDepois;

    public async Task RenovarAsync(Uri? portal, string agentId, Func<JsonObject, Task<JsonObject>> consultar)
    {
        if (portal is null || DateTimeOffset.UtcNow < _tentarDepois || !await _trava.WaitAsync(0))
        {
            return;
        }
        try
        {
            SelecionarMaquina(agentId);
            _tentarDepois = DateTimeOffset.UtcNow.AddSeconds(15);
            if (_token is null && SessaoLembrada.Ler(agentId) is { } lembrete)
            {
                await AutenticarAsync(portal, agentId, "janela/renovar", new JsonObject { ["lembrete"] = lembrete });
            }
            if (_token is not null)
            {
                var resultado = await AutorizarAsync(consultar);
                if (Texto(resultado, "estado") == "sem_acesso")
                {
                    _token = null;
                }
            }
        }
        catch (Exception ex) when (FalhaEsperada(ex))
        {
            // A última concessão válida continua no núcleo até a expiração.
        }
        finally
        {
            _trava.Release();
        }
    }

    public async Task<JsonObject> AtenderAsync(Uri? portal, string agentId, JsonObject pedido, IntPtr janela,
        Func<JsonObject, Task<JsonObject>> consultar)
    {
        await _trava.WaitAsync();
        try
        {
            SelecionarMaquina(agentId);
            string? acao = Texto(pedido, "acao");
            if (acao == "sair")
            {
                string? lembrete = SessaoLembrada.Ler(agentId);
                SessaoLembrada.Esquecer(agentId);
                _token = _desafio = null;
                await consultar(new JsonObject { ["acao"] = "esquecer" });
                if (portal is not null && lembrete is not null)
                {
                    await PostarAsync(portal, "janela/esquecer", new JsonObject { ["lembrete"] = lembrete });
                }
                return Estado("ok");
            }
            if (portal is null)
            {
                return Estado("indisponivel");
            }
            if (acao is "opcoes" or "windows")
            {
                var opcoes = await PostarAsync(portal, "opcoes", corpo: null);
                string? tenant = Texto(opcoes?["janela_microsoft"] as JsonObject, "tenant");
                string? clientId = Texto(opcoes?["janela_microsoft"] as JsonObject, "client_id");
                if (acao == "opcoes")
                {
                    return new JsonObject { ["estado"] = "ok", ["contaWindows"] = tenant is not null && clientId is not null };
                }
                if (tenant is null || clientId is null)
                {
                    return Estado("indisponivel");
                }
                using var prazo = new CancellationTokenSource(TimeSpan.FromMinutes(3));
                string? idToken = await EntrarComMicrosoft.EntrarAsync(tenant, clientId, janela, prazo.Token);
                if (idToken is null)
                {
                    return Estado("indisponivel");
                }
                var respostaWindows = await AutenticarAsync(portal, agentId, "microsoft/janela", new JsonObject { ["id_token"] = idToken });
                return Texto(respostaWindows, "estado") == "ok" ? await AutorizarAsync(consultar) : respostaWindows;
            }
            JsonObject resposta = acao == "entrar"
                ? await AutenticarAsync(portal, agentId, "login",
                    new JsonObject { ["email"] = Texto(pedido, "email"), ["password"] = Texto(pedido, "senha") })
                : await AutenticarAsync(portal, agentId, "codigo",
                    new JsonObject { ["codigo"] = Texto(pedido, "codigo"), ["desafio"] = _desafio });
            return Texto(resposta, "estado") == "ok" ? await AutorizarAsync(consultar) : resposta;
        }
        catch (Exception ex) when (FalhaEsperada(ex))
        {
            return Estado("indisponivel");
        }
        finally
        {
            _trava.Release();
        }
    }

    public async Task<JsonObject> ConsultarPortalAsync(Uri? portal, string agentId, JsonObject pedido,
        Func<JsonObject, Task<JsonObject>> consultar, Func<long, Task<bool>> confirmarPasta)
    {
        if (portal is null) return Estado("indisponivel");
        await RenovarAsync(portal, agentId, consultar);
        if (_maquina != agentId || _token is not { } token) return Estado("sem_acesso");
        try
        {
            using var cliente = CriarCliente(portal);
            cliente.BaseAddress = new Uri(portal, "/api/v1/");
            cliente.DefaultRequestHeaders.Authorization = new("Bearer", token);
            string janela = $"janela/{Uri.EscapeDataString(agentId)}";
            string? acao = Texto(pedido, "acao");
            if (acao == "catalogo_portal") return await LerPortalAsync(cliente, janela);
            if (acao == "historico_portal") return await LerPortalAsync(cliente, $"{janela}/execucoes");
            if (acao == "versoes_para_assinar") return await LerPortalAsync(cliente, $"{janela}/versoes-para-assinar");
            if (pedido["automacao"] is not JsonValue id || !id.TryGetValue(out long automacao) || automacao <= 0)
                return Estado("indisponivel");
            string baseDaAutomacao = $"automations/{automacao}";
            if (acao == "formulario") return await LerPortalAsync(cliente, $"{baseDaAutomacao}/formulario");
            if (acao == "itens")
            {
                int pular = pedido["pular"] is JsonValue pagina && pagina.TryGetValue(out int n) ? Math.Max(n, 0) : 0;
                string busca = Texto(pedido, "busca")?.Trim() ?? "";
                if (busca.Length > 120) busca = busca[..120];
                string filtro = busca.Length == 0 ? "" : $"&busca={Uri.EscapeDataString(busca)}";
                return await LerPortalAsync(cliente, $"{baseDaAutomacao}/itens?ativos=true&limite=100&pular={pular}{filtro}");
            }
            if (acao != "executar" || pedido["chaves"] is not JsonArray chaves || pedido["parametros"] is not JsonObject parametros)
                return Estado("indisponivel");

            JsonObject catalogo = await LerPortalAsync(cliente, janela);
            if (Texto(catalogo, "estado") != "ok") return catalogo;
            var dados = catalogo["dados"] as JsonObject;
            var pasta = Encontrar(dados?["locais"], automacao);
            var ficha = pasta ?? Encontrar(dados?["automacoes"], automacao);
            if (ficha?["pode_executar"]?.GetValue<bool>() != true || dados?["maquina"]?["id"] is not JsonValue maquina)
                return Estado("sem_acesso");
            bool local = pasta is not null && Texto(pasta, "assinada") is null;
            if (local && !await confirmarPasta(automacao)) return new JsonObject
            {
                ["estado"] = "indisponivel", ["mensagem"] = "Execução cancelada na confirmação da pasta."
            };
            if (_maquina != agentId || _token != token) return Estado("sem_acesso");
            return await LerPortalAsync(cliente, $"{baseDaAutomacao}/itens/pedir-execucao", new JsonObject
            {
                ["maquina_id"] = maquina.DeepClone(),
                ["chaves"] = chaves.DeepClone(),
                ["parametros"] = parametros.DeepClone(),
                ["com_filiais"] = pedido["com_filiais"] is JsonValue incluir && incluir.TryGetValue(out bool sim) && sim,
                ["local"] = local
            });
        }
        catch (Exception ex) when (FalhaEsperada(ex))
        {
            return Estado("indisponivel");
        }
    }

    /// <summary>
    /// A sessão desta janela num caminho de <c>janela/{agent}/</c> (o "Assinar versões"): sem corpo, GET; com corpo, POST.
    /// O token fica aqui; a resposta é <c>{estado, dados?, mensagem?}</c>. Prazo maior: o Portal confere o pacote.
    /// </summary>
    public async Task<JsonObject> JanelaAsync(Uri? portal, string agentId, string rota, JsonObject? corpo,
        Func<JsonObject, Task<JsonObject>> consultar)
    {
        if (portal is null) return Estado("indisponivel");
        await RenovarAsync(portal, agentId, consultar);
        if (_maquina != agentId || _token is not { } token) return Estado("sem_acesso");
        try
        {
            using var cliente = CriarCliente(portal, TimeSpan.FromSeconds(60));
            cliente.BaseAddress = new Uri(portal, "/api/v1/");
            cliente.DefaultRequestHeaders.Authorization = new("Bearer", token);
            return await LerPortalAsync(cliente, $"janela/{Uri.EscapeDataString(agentId)}/{rota}", corpo);
        }
        catch (Exception ex) when (FalhaEsperada(ex))
        {
            return Estado("indisponivel");
        }
    }

    private static JsonObject? Encontrar(JsonNode? lista, long id) =>
        (lista as JsonArray)?.OfType<JsonObject>().FirstOrDefault(ficha => ficha["id"]?.GetValue<long>() == id);

    private static async Task<JsonObject> LerPortalAsync(HttpClient cliente, string rota, JsonObject? corpo = null)
    {
        using var resposta = corpo is null ? await cliente.GetAsync(rota) : await cliente.PostAsJsonAsync(rota, corpo);
        if (resposta.StatusCode is System.Net.HttpStatusCode.Unauthorized or System.Net.HttpStatusCode.Forbidden)
            return Estado("sem_acesso");
        var dados = await resposta.Content.ReadFromJsonAsync<JsonObject>();
        if (resposta.IsSuccessStatusCode)
            return new JsonObject { ["estado"] = "ok", ["dados"] = dados };
        var erro = dados?["error"] as JsonObject;
        var detalhes = (erro?["details"] ?? dados?["detail"]) as JsonObject;
        return new JsonObject
        {
            ["estado"] = "indisponivel",
            // A recusa da publicação vem como {erro, codigo, motivo}.
            ["mensagem"] = Texto(dados, "detail") ?? Texto(erro, "message") ?? Texto(dados, "erro"),
            ["campos"] = detalhes?["campos"]?.DeepClone()
        };
    }

    private void SelecionarMaquina(string agentId)
    {
        if (_maquina != agentId)
        {
            _maquina = agentId;
            _token = _desafio = null;
        }
    }

    private Task<JsonObject> AutorizarAsync(Func<JsonObject, Task<JsonObject>> consultar) =>
        consultar(new JsonObject { ["acao"] = "autorizar", ["token"] = _token });

    private async Task<JsonObject> AutenticarAsync(Uri portal, string agentId, string rota, JsonObject corpo)
    {
        corpo["janela"] = agentId;
        using var cliente = CriarCliente(portal);
        using var http = await cliente.PostAsJsonAsync(new Uri(portal, $"/api/v1/auth/{rota}"), corpo);
        if (http.StatusCode == System.Net.HttpStatusCode.TooManyRequests)
            return new JsonObject { ["estado"] = "indisponivel", ["mensagem"] = "Aguarde alguns minutos antes de tentar entrar novamente." };
        if (http.StatusCode is System.Net.HttpStatusCode.Unauthorized or System.Net.HttpStatusCode.UnprocessableEntity)
        {
            var erro = await http.Content.ReadFromJsonAsync<JsonObject>();
            if (erro?["voltar_ao_login"] is JsonValue voltar && voltar.TryGetValue(out bool reiniciar) && reiniciar)
                _desafio = null;
            return new JsonObject
            {
                ["estado"] = "credenciais",
                ["mensagem"] = Texto(erro, "erro"),
                ["pedirCodigo"] = rota == "codigo" && _desafio is not null
            };
        }
        if (!http.IsSuccessStatusCode) return Estado("indisponivel");
        JsonObject? resposta = await http.Content.ReadFromJsonAsync<JsonObject>();
        if (Texto(resposta, "access_token") is { } token)
        {
            _token = token;
            _desafio = null;
            if (Texto(resposta, "lembrete") is { } lembrete)
            {
                SessaoLembrada.Guardar(agentId, lembrete);
            }
            return Estado("ok");
        }
        if (Texto(resposta, "desafio") is { } desafio)
        {
            _desafio = desafio;
            return Estado("codigo");
        }
        return Estado("credenciais");
    }

    private static async Task<JsonObject?> PostarAsync(Uri portal, string rota, JsonObject? corpo)
    {
        using var cliente = CriarCliente(portal);
        var uri = new Uri(portal, $"/api/v1/auth/{rota}");
        using var resposta = corpo is null ? await cliente.GetAsync(uri) : await cliente.PostAsJsonAsync(uri, corpo);
        return resposta.IsSuccessStatusCode && resposta.StatusCode != System.Net.HttpStatusCode.NoContent
            ? await resposta.Content.ReadFromJsonAsync<JsonObject>() : null;
    }

    private static HttpClient CriarCliente(Uri portal, TimeSpan? prazo = null)
    {
        var handler = new HttpClientHandler { AllowAutoRedirect = false, UseCookies = false, UseProxy = false };
        handler.ServerCertificateCustomValidationCallback = (_, certificado, _, erro) =>
            erro == System.Net.Security.SslPolicyErrors.None || certificado is X509Certificate2 cert
                && ConfiancaDoPortal.ConfereComACaDoAgent(cert, portal.Host);
        return new HttpClient(handler) { Timeout = prazo ?? TimeSpan.FromSeconds(5), MaxResponseContentBufferSize = 4 * 1024 * 1024 };
    }

    private static bool FalhaEsperada(Exception ex) =>
        ex is HttpRequestException or OperationCanceledException or IOException or UnauthorizedAccessException or JsonException
            or InvalidOperationException or System.Security.Cryptography.CryptographicException;

    private static string? Texto(JsonObject? dados, string chave) =>
        dados?[chave] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;

    private static JsonObject Estado(string estado) => new() { ["estado"] = estado };
}
