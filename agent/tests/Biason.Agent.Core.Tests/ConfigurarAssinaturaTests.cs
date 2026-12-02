using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Bandeja;
using Biason.Agent.Confianca;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// ADR-043, a assinatura com uma senha só: na primeira vez, a janela cria a raiz e as chaves agent e conteudo com a
/// mesma senha forte e a raiz assina a declaração que o Agent (e o Portal) aceitam; senha errada não cria nada; perto
/// de vencer, a mesma senha renova com as mesmas chaves; raiz de outro PC, a janela não inventa uma.
/// </summary>
[Collection("PastaDasChaves")]
public sealed class ConfigurarAssinaturaTests : IDisposable
{
    private const string Senha = "Cofre-da-Biason-2026!";
    private readonly PastaTemporaria _pasta = new();
    private readonly string _antes = AssinaturaDaPasta.PastaDasChaves;

    public ConfigurarAssinaturaTests() => AssinaturaDaPasta.PastaDasChaves = Path.Combine(_pasta.Caminho, "chaves");

    public void Dispose()
    {
        AssinaturaDaPasta.PastaDasChaves = _antes;
        _pasta.Dispose();
    }

    private static JsonObject SemNada() => new() { ["raiz"] = null, ["declaracao"] = null, ["proxima_sequencia"] = 1, ["pode_configurar"] = true };

    /// <summary>A situação que o Portal devolveria depois de receber a declaração.</summary>
    private static JsonObject Depois(JsonObject corpo, int diasRestantes)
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
            ["pode_configurar"] = true,
        };
    }

    private static DeclaracaoVerificada VerificarNoAgent(JsonObject corpo) =>
        new VerificadorDePublicacao(corpo["raiz_pem"]!.GetValue<string>(), TimeProvider.System)
            .VerificarDeclaracao(Encoding.UTF8.GetBytes(corpo["declaracao"]!.ToJsonString()), 0);

    [Fact]
    public void Na_primeira_vez_uma_senha_cria_a_raiz_e_as_chaves_e_a_declaracao_vale_no_Agent()
    {
        Assert.Equal(ConfiguracaoDaAssinatura.Passo.Configurar, ConfiguracaoDaAssinatura.Avaliar(SemNada()));
        Assert.True(ConfiguracaoDaAssinatura.Primeira);
        Assert.Throws<InvalidOperationException>(() => ConfiguracaoDaAssinatura.Configurar(SemNada(), "curta", DateTimeOffset.UtcNow));
        Assert.True(ConfiguracaoDaAssinatura.Primeira); // senha fraca: nada criado

        ConfiguracaoDaAssinatura.Feito feito = ConfiguracaoDaAssinatura.Configurar(SemNada(), Senha, DateTimeOffset.UtcNow);
        using ECDsa conteudo = feito.Conteudo;
        foreach (string papel in ConfiguracaoDaAssinatura.Papeis)
        {
            Assert.StartsWith("-----BEGIN ENCRYPTED PRIVATE KEY-----", File.ReadAllText(ConfiguracaoDaAssinatura.Privada(papel)));
            Assert.True(File.Exists(ConfiguracaoDaAssinatura.Publica(papel)));
        }

        DeclaracaoVerificada declarada = VerificarNoAgent(feito.Corpo);
        Assert.Equal(1, declarada.Sequencia);
        Assert.Equal(ConfiguracaoDaAssinatura.KeyIdLocal("raiz"), declarada.RaizKeyId);
        Assert.Equal(Papel.Conteudo, declarada.Chaves[ConfiguracaoDaAssinatura.KeyIdLocal("conteudo")!].Papel);
        Assert.Equal(Papel.Agent, declarada.Chaves[ConfiguracaoDaAssinatura.KeyIdLocal("agent")!].Papel);
        Assert.InRange((declarada.ValidaAte - declarada.EmitidaEm).TotalDays, 364.9, 365.1);
        Assert.EndsWith("-----END PUBLIC KEY-----\n", feito.Corpo["raiz_pem"]!.GetValue<string>());
        Assert.Equal(AssinaturaDaPasta.KeyId(conteudo), ConfiguracaoDaAssinatura.KeyIdLocal("conteudo"));

        // Declarada e longe de vencer: pronto, sem senha.
        Assert.Equal(ConfiguracaoDaAssinatura.Passo.Pronto, ConfiguracaoDaAssinatura.Avaliar(Depois(feito.Corpo, 300)));
    }

    [Fact]
    public void Senha_errada_nao_cria_nada_e_perto_de_vencer_a_mesma_senha_renova_com_as_mesmas_chaves()
    {
        ConfiguracaoDaAssinatura.Feito primeira = ConfiguracaoDaAssinatura.Configurar(SemNada(), Senha, DateTimeOffset.UtcNow);
        primeira.Conteudo.Dispose();
        JsonObject vencendo = Depois(primeira.Corpo, 10);
        Assert.Equal(ConfiguracaoDaAssinatura.Passo.Configurar, ConfiguracaoDaAssinatura.Avaliar(vencendo));
        Assert.False(ConfiguracaoDaAssinatura.Primeira);

        Assert.Throws<ConfiguracaoDaAssinatura.SenhaNaoConfere>(() => ConfiguracaoDaAssinatura.Configurar(vencendo, "Outra-senha-forte-2026!", DateTimeOffset.UtcNow));
        ConfiguracaoDaAssinatura.Feito renovada = ConfiguracaoDaAssinatura.Configurar(vencendo, Senha, DateTimeOffset.UtcNow);
        renovada.Conteudo.Dispose();
        DeclaracaoVerificada antes = VerificarNoAgent(primeira.Corpo);
        DeclaracaoVerificada depois = VerificarNoAgent(renovada.Corpo);
        Assert.Equal(2, depois.Sequencia);
        Assert.Equal(antes.RaizKeyId, depois.RaizKeyId);
        Assert.Equal(antes.Chaves.Keys.Order(), depois.Chaves.Keys.Order());
    }

    [Fact]
    public void A_raiz_do_Portal_e_de_outro_PC_a_janela_nao_cria_outra()
    {
        using var outraRaiz = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        JsonObject situacao = SemNada();
        situacao["raiz"] = new JsonObject { ["key_id"] = AssinaturaDaPasta.KeyId(outraRaiz), ["pem"] = ConfiguracaoDaAssinatura.PemPublica(outraRaiz) };
        Assert.Equal(ConfiguracaoDaAssinatura.Passo.SemARaiz, ConfiguracaoDaAssinatura.Avaliar(situacao));
    }

    [Fact]
    public void A_chave_aberta_na_configuracao_assina_a_pasta_e_passa_na_cadeia()
    {
        ConfiguracaoDaAssinatura.Feito feito = ConfiguracaoDaAssinatura.Configurar(SemNada(), Senha, DateTimeOffset.UtcNow);
        using ECDsa conteudo = feito.Conteudo;
        var manifesto = new JsonObject
        {
            ["formato"] = "biason-release/1", ["tipo"] = "pasta", ["chave"] = "biason.eco-local-maq65", ["versao"] = "1.0.0-pasta.1",
            ["versao_minima"] = "0.0.0", ["publicado_em"] = "2026-12-01T18:00:00Z",
            ["arquivos"] = new JsonArray(new JsonObject { ["caminho"] = "eco/__main__.py", ["sha256"] = new string('a', 64), ["tamanho"] = 12 }),
            ["entrada"] = new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "python-module", ["modulo"] = "eco" },
        };
        JsonObject envelope = AssinaturaDaPasta.Assinar(manifesto, conteudo);
        ManifestoVerificado verificado = VerificadorDePublicacao.VerificarManifesto(Encoding.UTF8.GetBytes(envelope.ToJsonString()), VerificarNoAgent(feito.Corpo), null);
        Assert.Equal(ConfiguracaoDaAssinatura.KeyIdLocal("conteudo"), verificado.AssinadoPor);
    }
}
