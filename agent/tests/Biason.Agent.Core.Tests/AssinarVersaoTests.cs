using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Bandeja;
using Biason.Agent.Confianca;

namespace Biason.Agent.Core.Tests;

/// <summary>As chaves deste "PC" de teste (raiz, agent e conteudo com uma senha), criadas uma vez numa pasta temporária.</summary>
public sealed class ChavesDeTeste : IDisposable
{
    public const string Senha = "Cofre-da-Biason-2026!";
    private readonly PastaTemporaria _pasta = new();

    public ChavesDeTeste()
    {
        string antes = AssinaturaDaPasta.PastaDasChaves;
        AssinaturaDaPasta.PastaDasChaves = Pasta;
        try
        {
            ConfiguracaoDaAssinatura.Feito feito = ConfiguracaoDaAssinatura.Configurar(SemNada(admin: true), Senha, DateTimeOffset.UtcNow);
            using (feito.Conteudo)
            {
                KeyIdConteudo = AssinaturaDaPasta.KeyId(feito.Conteudo);
            }

            Corpo = feito.Corpo;
        }
        finally
        {
            AssinaturaDaPasta.PastaDasChaves = antes;
        }
    }

    public string Pasta => Path.Combine(_pasta.Caminho, "chaves");

    /// <summary><c>{raiz_pem, declaracao}</c>, como o Portal recebeu.</summary>
    public JsonObject Corpo { get; }

    public string KeyIdConteudo { get; }

    public static JsonObject SemNada(bool admin) =>
        new() { ["raiz"] = null, ["declaracao"] = null, ["proxima_sequencia"] = 1, ["pode_configurar"] = admin };

    /// <summary>A situação que o Portal devolve (<c>GET /janela/{agent}/assinatura</c>) com a declaração recebida.</summary>
    public static JsonObject Situacao(JsonObject corpo, int diasRestantes, bool admin)
    {
        var declaracao = (JsonObject)corpo["declaracao"]!;
        string raizPem = corpo["raiz_pem"]!.GetValue<string>();
        using var raiz = ECDsa.Create();
        raiz.ImportFromPem(raizPem);
        return new JsonObject
        {
            ["raiz"] = new JsonObject { ["key_id"] = AssinaturaDaPasta.KeyId(raiz), ["pem"] = raizPem },
            ["declaracao"] = new JsonObject
            {
                ["sequencia"] = declaracao["declaracao"]!["sequencia"]!.DeepClone(), ["valida"] = true, ["dias_restantes"] = diasRestantes,
                ["raiz_key_id"] = declaracao["assinatura"]!["key_id"]!.DeepClone(), ["chaves"] = declaracao["declaracao"]!["chaves"]!.DeepClone(),
            },
            ["proxima_sequencia"] = declaracao["declaracao"]!["sequencia"]!.GetValue<long>() + 1,
            ["pode_configurar"] = admin,
        };
    }

    /// <summary>A declaração como o Agent a confere (com a raiz).</summary>
    public static DeclaracaoVerificada Verificar(JsonObject corpo) =>
        new VerificadorDePublicacao(corpo["raiz_pem"]!.GetValue<string>(), TimeProvider.System)
            .VerificarDeclaracao(Encoding.UTF8.GetBytes(corpo["declaracao"]!.ToJsonString()), 0);

    public void Dispose() => _pasta.Dispose();
}

/// <summary>
/// "Assinar versões" na janela (09/12/2026): a janela confere o pedido do Portal antes de pedir a senha (hash do
/// manifesto, tipo automação, pacote, versão e commit da versão listada), mostra o commit inteiro, o SHA-256 do pacote
/// e o hash; só com o Sim pede a senha; recusa chave que não está declarada; cancelar não manda nada ao Portal; e o
/// envelope assinado aqui passa na conferência do Agent pela cadeia inteira. O Portal nunca assina.
/// </summary>
[Collection("PastaDasChaves")]
public sealed class AssinarVersaoTests : IClassFixture<ChavesDeTeste>, IDisposable
{
    private const long VersaoId = 42;
    private const string Commit = "0123456789abcdef0123456789abcdef01234567";
    private static readonly string PacoteSha = Convert.ToHexStringLower(SHA256.HashData("pacote do robo"u8));
    private readonly ChavesDeTeste _chaves;
    private readonly string _antes = AssinaturaDaPasta.PastaDasChaves;
    private readonly PastaTemporaria _vazia = new();

    public AssinarVersaoTests(ChavesDeTeste chaves)
    {
        _chaves = chaves;
        AssinaturaDaPasta.PastaDasChaves = chaves.Pasta;
    }

    public void Dispose()
    {
        AssinaturaDaPasta.PastaDasChaves = _antes;
        _vazia.Dispose();
    }

    private static JsonObject Manifesto(string tipo = "automacao") => new()
    {
        ["formato"] = "biason-release/1", ["tipo"] = tipo, ["chave"] = "biason.robo", ["versao"] = "1.2.0",
        ["versao_minima"] = "0.0.0", ["publicado_em"] = "2026-12-09T12:00:00Z", ["commit"] = Commit,
        ["pacote"] = new JsonObject { ["sha256"] = PacoteSha, ["tamanho"] = 2048 },
        ["arquivos"] = new JsonArray(
            new JsonObject { ["caminho"] = "automation.yaml", ["sha256"] = new string('a', 64), ["tamanho"] = 100 },
            new JsonObject { ["caminho"] = "robo/__main__.py", ["sha256"] = new string('c', 64), ["tamanho"] = 200 }),
        ["entrada"] = new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "python-module", ["modulo"] = "robo" },
    };

    private static JsonObject Pedido(JsonObject manifesto, string? hash = null, params string[] declaradas) => new()
    {
        ["pedido"] = "pas_teste", ["expira_em"] = "2026-12-10T12:00:00+00:00", ["versao_id"] = VersaoId, ["automation_id"] = 7,
        ["automacao"] = "Robô de teste", ["tipo"] = manifesto["tipo"]!.DeepClone(), ["chave"] = "biason.robo", ["versao"] = "1.2.0",
        ["commit"] = Commit, ["pacote"] = manifesto["pacote"]!.DeepClone(), ["arquivos"] = 2, ["entrada"] = manifesto["entrada"]!.DeepClone(),
        ["hash_do_manifesto"] = hash ?? AssinaturaDaPasta.HashDoManifesto(manifesto),
        ["chaves_declaradas"] = new JsonArray(declaradas.Select(k => (JsonNode)k).ToArray()),
        ["declaracao"] = 1, ["manifesto"] = manifesto,
    };

    private JsonObject PedidoValido() => Pedido(Manifesto(), null, _chaves.KeyIdConteudo);

    private static JsonObject Listada(string? pacote = null, string commit = Commit) => new()
    {
        ["versao_id"] = VersaoId, ["automation_id"] = 7, ["automacao"] = "Robô de teste", ["versao"] = "1.2.0",
        ["repositorio"] = "biason/robo", ["commit"] = commit, ["tag"] = "v1.2.0", ["ramo"] = null,
        ["pacote_sha256"] = pacote ?? PacoteSha, ["criada_em"] = "2026-12-09T11:00:00+00:00",
    };

    /// <summary>O Portal visto pela janela: as respostas por "GET rota" / "POST rota" e as chamadas feitas.</summary>
    private sealed class PortalFalso
    {
        public Dictionary<string, Func<JsonObject?, JsonObject>> Respostas { get; } = [];

        public List<(string Chamada, JsonObject? Corpo)> Chamadas { get; } = [];

        public void Responder(string chamada, JsonObject dados) =>
            Respostas[chamada] = _ => new JsonObject { ["estado"] = "ok", ["dados"] = dados.DeepClone() };

        public Task<JsonObject> Chamar(string rota, JsonObject? corpo)
        {
            string chamada = $"{(corpo is null ? "GET" : "POST")} {rota}";
            Chamadas.Add((chamada, corpo?.DeepClone() as JsonObject));
            return Task.FromResult(Respostas.TryGetValue(chamada, out var resposta) ? resposta(corpo) : new JsonObject { ["estado"] = "indisponivel" });
        }

        public bool Enviou(string chamada) => Chamadas.Any(c => c.Chamada == chamada);
    }

    private PortalFalso Portal(JsonObject? pedido = null, JsonObject? situacao = null, JsonObject? listada = null)
    {
        var portal = new PortalFalso();
        portal.Responder("GET assinatura", situacao ?? ChavesDeTeste.Situacao(_chaves.Corpo, 300, admin: false));
        portal.Responder("GET versoes-para-assinar", new JsonObject { ["pronta"] = true, ["versoes"] = new JsonArray(listada ?? Listada()) });
        portal.Responder($"POST versoes/{VersaoId}/assinatura/pedido", pedido ?? PedidoValido());
        portal.Responder($"POST versoes/{VersaoId}/assinatura", new JsonObject
        {
            ["situacao"] = "assinada", ["automation_id"] = 7, ["versao_id"] = VersaoId,
        });
        return portal;
    }

    /// <summary>A janela por fora: quantas vezes confirmou e pediu a senha, com o que pediu.</summary>
    private sealed class JanelaFalsa(bool confirma, params string?[] senhas)
    {
        private int _senha;

        public List<string> Confirmacoes { get; } = [];

        public List<PedidoDeSenha> Senhas { get; } = [];

        public bool Confirmar(string texto)
        {
            Confirmacoes.Add(texto);
            return confirma;
        }

        public string? PedirSenha(PedidoDeSenha pedido)
        {
            Senhas.Add(pedido);
            return _senha < senhas.Length ? senhas[_senha++] : null;
        }
    }

    private static Task<JsonObject> Assinar(PortalFalso portal, JanelaFalsa janela) =>
        new AssinarVersao(portal.Chamar, janela.Confirmar, janela.PedirSenha).AssinarAsync(VersaoId);

    [Fact]
    public void O_resumo_mostra_o_commit_inteiro_o_sha_do_pacote_e_o_hash_do_manifesto()
    {
        JsonObject pedido = PedidoValido();
        AssinaturaDaVersao.Resumo resumo = AssinaturaDaVersao.Conferir(VersaoId, pedido, Listada());
        string texto = AssinaturaDaVersao.TextoDaConfirmacao(resumo);

        Assert.Contains($"Commit: {Commit}", texto, StringComparison.Ordinal);
        Assert.Contains($"SHA-256 do pacote: {PacoteSha}", texto, StringComparison.Ordinal);
        Assert.Contains($"Hash do manifesto: {AssinaturaDaPasta.HashDoManifesto(Manifesto())}", texto, StringComparison.Ordinal);
        Assert.Contains("Automação: Robô de teste", texto, StringComparison.Ordinal);
        Assert.Contains("Versão: 1.2.0 (biason.robo)", texto, StringComparison.Ordinal);
        Assert.Contains("Repositório: biason/robo", texto, StringComparison.Ordinal);
        Assert.Contains("Tag: v1.2.0", texto, StringComparison.Ordinal);
        Assert.DoesNotContain("Ramo:", texto, StringComparison.Ordinal);
        Assert.Contains("Arquivos no pacote: 2", texto, StringComparison.Ordinal);
        Assert.Contains("Tamanho do pacote: 2 KB (2.048 bytes)", texto, StringComparison.Ordinal);
        Assert.Equal("1,5 MB (1.572.864 bytes)", AssinaturaDaVersao.Tamanho(1_572_864));
        Assert.Contains("Como roda: python -m robo, em segundo plano", texto, StringComparison.Ordinal);
        Assert.Contains("Pedido válido até:", texto, StringComparison.Ordinal);
        Assert.Equal(DateTimeOffset.Parse("2026-12-10T12:00:00+00:00", System.Globalization.CultureInfo.InvariantCulture), resumo.ValidoAte);
        Assert.Equal([_chaves.KeyIdConteudo], resumo.ChavesDeclaradas);
    }

    [Theory]
    [InlineData("hash", "hash do manifesto")]
    [InlineData("manifesto mudado", "hash do manifesto")]
    [InlineData("tipo pasta", "não é uma automação")]
    [InlineData("pacote da lista", "SHA-256 do pacote")]
    [InlineData("commit da lista", "commit")]
    [InlineData("outra versao", "não é da versão escolhida")]
    [InlineData("sem chaves", "chaves de conteúdo declaradas")]
    public void O_pedido_que_nao_confere_e_recusado(string caso, string motivo)
    {
        JsonObject pedido = PedidoValido();
        JsonObject listada = Listada();
        switch (caso)
        {
            case "hash":
                pedido["hash_do_manifesto"] = new string('0', 64);
                break;
            case "manifesto mudado":
                // O Portal mostrou o hash de um manifesto e mandou outro (outra entrada).
                pedido["manifesto"]!["entrada"]!["modulo"] = "outro";
                break;
            case "tipo pasta":
                JsonObject pasta = Manifesto("pasta");
                pedido = Pedido(pasta, null, _chaves.KeyIdConteudo);
                break;
            case "pacote da lista":
                listada = Listada(pacote: new string('d', 64));
                break;
            case "commit da lista":
                listada = Listada(commit: new string('e', 40));
                break;
            case "outra versao":
                pedido["versao_id"] = VersaoId + 1;
                break;
            case "sem chaves":
                pedido["chaves_declaradas"] = new JsonArray();
                break;
        }

        var erro = Assert.Throws<InvalidOperationException>(() => AssinaturaDaVersao.Conferir(VersaoId, pedido, listada));
        Assert.StartsWith("Nada foi assinado:", erro.Message, StringComparison.Ordinal);
        Assert.Contains(motivo, erro.Message, StringComparison.Ordinal);
    }

    [Fact]
    public async Task Hash_que_nao_confere_e_recusado_sem_mostrar_nem_pedir_a_senha()
    {
        PortalFalso portal = Portal(Pedido(Manifesto(), new string('0', 64), _chaves.KeyIdConteudo));
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("recusada", resultado["estado"]!.GetValue<string>());
        Assert.Contains("hash do manifesto", resultado["mensagem"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Empty(janela.Confirmacoes);
        Assert.Empty(janela.Senhas);
        Assert.False(portal.Enviou($"POST versoes/{VersaoId}/assinatura"));
    }

    [Fact]
    public async Task Chave_que_nao_esta_declarada_e_recusada_e_nada_vai_ao_Portal()
    {
        PortalFalso portal = Portal(Pedido(Manifesto(), null, "0123456789abcdef"));
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("recusada", resultado["estado"]!.GetValue<string>());
        Assert.Contains($"({_chaves.KeyIdConteudo}) não é uma chave de conteúdo declarada", resultado["mensagem"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Single(janela.Senhas);
        Assert.False(portal.Enviou($"POST versoes/{VersaoId}/assinatura"));
    }

    [Fact]
    public async Task Cancelar_na_confirmacao_nao_pede_a_senha_nem_envia()
    {
        PortalFalso portal = Portal();
        var janela = new JanelaFalsa(confirma: false, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("cancelada", resultado["estado"]!.GetValue<string>());
        Assert.Single(janela.Confirmacoes);
        Assert.Empty(janela.Senhas);
        Assert.False(portal.Enviou($"POST versoes/{VersaoId}/assinatura"));
    }

    [Fact]
    public async Task Cancelar_na_senha_nao_envia()
    {
        PortalFalso portal = Portal();
        var janela = new JanelaFalsa(confirma: true); // sem senha: a pessoa clicou em Cancelar

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("cancelada", resultado["estado"]!.GetValue<string>());
        Assert.Equal("Assinatura cancelada. Nada foi enviado ao Portal.", resultado["mensagem"]!.GetValue<string>());
        Assert.Single(janela.Senhas);
        Assert.False(portal.Enviou($"POST versoes/{VersaoId}/assinatura"));
    }

    [Fact]
    public async Task Assina_com_a_senha_e_o_envelope_passa_na_conferencia_do_Agent()
    {
        PortalFalso portal = Portal();
        var janela = new JanelaFalsa(confirma: true, "Senha-errada-2026!", ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("ok", resultado["estado"]!.GetValue<string>());
        Assert.Equal(_chaves.KeyIdConteudo, resultado["dados"]!["key_id"]!.GetValue<string>());
        Assert.Contains("Robô de teste 1.2.0 assinada neste PC", resultado["mensagem"]!.GetValue<string>(), StringComparison.Ordinal);
        // A senha errada volta com o aviso; a página nunca recebe o envelope.
        Assert.Equal(new string?[] { null, "A senha não confere." }, janela.Senhas.Select(s => s.Aviso));
        Assert.All(janela.Senhas, s => Assert.False(s.Criar));
        Assert.DoesNotContain("assinaturas", resultado.ToJsonString(), StringComparison.Ordinal);
        Assert.Equal(["GET assinatura", "GET versoes-para-assinar", $"POST versoes/{VersaoId}/assinatura/pedido", $"POST versoes/{VersaoId}/assinatura"],
            portal.Chamadas.Select(c => c.Chamada));

        JsonObject envelope = (JsonObject)portal.Chamadas[^1].Corpo!["envelope"]!;
        ManifestoVerificado verificado = VerificadorDePublicacao.VerificarManifesto(
            Encoding.UTF8.GetBytes(envelope.ToJsonString()), ChavesDeTeste.Verificar(_chaves.Corpo), null);
        Assert.Equal(_chaves.KeyIdConteudo, verificado.AssinadoPor);
        Assert.Equal(AssinaturaDaPasta.HashDoManifesto(Manifesto()), verificado.DigestSha256Hex);
        Assert.Equal(TipoDePublicacao.Automacao, verificado.Manifesto.Tipo);
    }

    [Fact]
    public async Task Recusa_do_Portal_volta_com_a_mensagem_dele()
    {
        PortalFalso portal = Portal();
        portal.Respostas[$"POST versoes/{VersaoId}/assinatura"] = _ =>
            new JsonObject { ["estado"] = "indisponivel", ["mensagem"] = "Este pedido de assinatura já foi usado." };
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("recusada", resultado["estado"]!.GetValue<string>());
        Assert.Equal("O Portal recusou: Este pedido de assinatura já foi usado.", resultado["mensagem"]!.GetValue<string>());
    }

    [Fact]
    public async Task Versao_que_saiu_da_lista_nao_pede_o_manifesto()
    {
        JsonObject outra = Listada();
        outra["versao_id"] = VersaoId + 1;
        PortalFalso portal = Portal(listada: outra);
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("recusada", resultado["estado"]!.GetValue<string>());
        Assert.Contains("não está mais esperando assinatura", resultado["mensagem"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.False(portal.Enviou($"POST versoes/{VersaoId}/assinatura/pedido"));
    }

    [Fact]
    public async Task Sem_chaves_neste_PC_e_sem_ser_administrador_explica_o_que_falta()
    {
        AssinaturaDaPasta.PastaDasChaves = Path.Combine(_vazia.Caminho, "chaves");
        PortalFalso portal = Portal(situacao: ChavesDeTeste.SemNada(admin: false));
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("recusada", resultado["estado"]!.GetValue<string>());
        Assert.Contains("um administrador precisa assinar aqui uma vez", resultado["mensagem"]!.GetValue<string>(), StringComparison.Ordinal);
        Assert.Equal(["GET assinatura"], portal.Chamadas.Select(c => c.Chamada));
        Assert.Empty(janela.Senhas);
        Assert.False(Directory.Exists(AssinaturaDaPasta.PastaDasChaves)); // nada criado
    }

    [Fact]
    public async Task Na_primeira_vez_o_administrador_cria_a_senha_declara_e_assina_sem_digitar_de_novo()
    {
        AssinaturaDaPasta.PastaDasChaves = Path.Combine(_vazia.Caminho, "chaves");
        var portal = new PortalFalso();
        JsonObject? declarada = null;
        portal.Responder("GET assinatura", ChavesDeTeste.SemNada(admin: true));
        portal.Respostas["POST assinatura"] = corpo =>
        {
            declarada = corpo;
            return new JsonObject { ["estado"] = "ok", ["dados"] = new JsonObject { ["situacao"] = "recebida" } };
        };
        portal.Responder("GET versoes-para-assinar", new JsonObject { ["pronta"] = true, ["versoes"] = new JsonArray(Listada()) });
        // O Portal só conhece a chave deste PC depois de receber a declaração.
        portal.Respostas[$"POST versoes/{VersaoId}/assinatura/pedido"] = _ => new JsonObject
        {
            ["estado"] = "ok", ["dados"] = Pedido(Manifesto(), null, ConfiguracaoDaAssinatura.KeyIdLocal("conteudo")!),
        };
        portal.Responder($"POST versoes/{VersaoId}/assinatura", new JsonObject { ["situacao"] = "assinada" });
        var janela = new JanelaFalsa(confirma: true, ChavesDeTeste.Senha);

        JsonObject resultado = await Assinar(portal, janela);

        Assert.Equal("ok", resultado["estado"]!.GetValue<string>());
        PedidoDeSenha senha = Assert.Single(janela.Senhas);
        Assert.True(senha.Criar);
        Assert.Equal(AssinarVersao.TituloDaConfiguracao, senha.Titulo);
        Assert.NotNull(declarada);
        DeclaracaoVerificada verificada = ChavesDeTeste.Verificar(declarada!);
        string conteudo = ConfiguracaoDaAssinatura.KeyIdLocal("conteudo")!;
        Assert.Equal(Papel.Conteudo, verificada.Chaves[conteudo].Papel);
        JsonObject envelope = (JsonObject)portal.Chamadas[^1].Corpo!["envelope"]!;
        Assert.Equal(conteudo, VerificadorDePublicacao.VerificarManifesto(Encoding.UTF8.GetBytes(envelope.ToJsonString()), verificada, null).AssinadoPor);
    }

    [Fact]
    public void Antes_de_assinar_a_janela_decide_pela_situacao_do_Portal()
    {
        Assert.Equal(AssinaturaDaVersao.Antes.Assinar,
            AssinaturaDaVersao.Decidir(ChavesDeTeste.Situacao(_chaves.Corpo, 300, admin: false)).Passo);
        // Vence logo: quem é administrador renova; quem não é ainda assina, porque a declaração vale.
        Assert.Equal(AssinaturaDaVersao.Antes.Configurar,
            AssinaturaDaVersao.Decidir(ChavesDeTeste.Situacao(_chaves.Corpo, 10, admin: true)).Passo);
        Assert.Equal(AssinaturaDaVersao.Antes.Assinar,
            AssinaturaDaVersao.Decidir(ChavesDeTeste.Situacao(_chaves.Corpo, 10, admin: false)).Passo);

        // A raiz do Portal é de outro PC e a chave deste não está declarada.
        using var outraRaiz = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        JsonObject situacao = ChavesDeTeste.SemNada(admin: true);
        situacao["raiz"] = new JsonObject { ["key_id"] = AssinaturaDaPasta.KeyId(outraRaiz) };
        AssinaturaDaVersao.Decisao semARaiz = AssinaturaDaVersao.Decidir(situacao);
        Assert.Equal(AssinaturaDaVersao.Antes.Recusar, semARaiz.Passo);
        Assert.Contains("outro PC", semARaiz.Motivo, StringComparison.Ordinal);
    }

    [Theory]
    [InlineData("python-function", "tela", "Python, função rodar de robo.etapas, na tela (ocupa a máquina sozinha)")]
    [InlineData("powershell-script", "navegador", "PowerShell, scripts/rodar.ps1 -Modo \"dia todo\", com navegador")]
    public void A_entrada_aparece_em_palavras(string tipo, string modo, string esperado)
    {
        var entrada = new JsonObject { ["modo"] = modo, ["tipo"] = tipo };
        if (tipo == "python-function")
        {
            entrada["modulo"] = "robo.etapas";
            entrada["funcao"] = "rodar";
        }
        else
        {
            entrada["caminho"] = "scripts/rodar.ps1";
            entrada["argumentos"] = new JsonArray("-Modo", "dia todo");
        }

        Assert.Equal(esperado, AssinaturaDaVersao.DescreverEntrada(entrada));
    }
}
