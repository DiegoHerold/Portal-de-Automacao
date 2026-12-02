using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Bandeja;
using Biason.Agent.Confianca;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 5c, "Assinar esta pasta" na janela: a chave de conteúdo deste PC (senha forte, mesmo formato da
/// <c>tools/publicacao</c>), a conferência do que o Portal mandou assinar com a pasta de agora, a assinatura que a
/// conferência do Agent aceita pela cadeia inteira, e o Rodar da pasta assinada que recusa arquivo mudado.
/// </summary>
[Collection("PastaDasChaves")]
public sealed class AssinarPastaTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly string _antes = AssinaturaDaPasta.PastaDasChaves;
    private readonly string _dev;

    public AssinarPastaTests()
    {
        AssinaturaDaPasta.PastaDasChaves = Path.Combine(_pasta.Caminho, "chaves");
        _dev = Path.Combine(_pasta.Caminho, "dev");
        foreach (string pasta in new[] { "eco", ".venv/Scripts", ".git" })
        {
            Directory.CreateDirectory(Path.Combine(_dev, pasta));
        }

        File.WriteAllText(Path.Combine(_dev, "automation.yaml"), "id: biason.eco\nentrypoint:\n  type: python-module\n  module: eco\nexecution:\n  mode: segundo_plano\n");
        File.WriteAllText(Path.Combine(_dev, "eco", "__main__.py"), "print('eco')\n");
        File.WriteAllText(Path.Combine(_dev, ".venv", "Scripts", "python.exe"), "");
        File.WriteAllText(Path.Combine(_dev, ".git", "config"), "x");
        File.WriteAllText(Path.Combine(_dev, ".env"), "SENHA=nao-vai");
    }

    public void Dispose()
    {
        AssinaturaDaPasta.PastaDasChaves = _antes;
        _pasta.Dispose();
    }

    private JsonObject Manifesto(string modulo = "eco")
    {
        var arquivos = new JsonArray();
        foreach (PastasLocais.ArquivoDaPasta a in PastasLocais.ListarArquivos(_dev))
        {
            arquivos.Add(new JsonObject { ["caminho"] = a.Caminho, ["sha256"] = a.Sha256, ["tamanho"] = a.Tamanho });
        }

        return new JsonObject
        {
            ["formato"] = "biason-release/1", ["tipo"] = "pasta", ["chave"] = "biason.eco-local-maq65", ["versao"] = "1.0.0-pasta.1",
            ["versao_minima"] = "0.0.0", ["publicado_em"] = "2026-12-01T18:00:00Z", ["arquivos"] = arquivos,
            ["entrada"] = new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "python-module", ["modulo"] = modulo },
        };
    }

    [Fact]
    public void A_lista_da_pasta_deixa_de_fora_ambiente_git_e_env()
    {
        Assert.Equal(["automation.yaml", "eco/__main__.py"], PastasLocais.ListarArquivos(_dev).Select(a => a.Caminho));
    }

    [Theory]
    [InlineData("curta-123!A", false)]
    [InlineData("abcdefghijklmnopq", false)] // só minúsculas
    [InlineData("aaaaaaaaaaaaaaaaaaaaaaaaaaaa", false)] // repetida
    [InlineData("Senha-Forte-2026!", true)]
    [InlineData("uma frase longa com vinte e quatro letras", true)]
    public void Senha_forte(string senha, bool aceita) => Assert.Equal(aceita, AssinaturaDaPasta.ProblemaDaSenha(senha) is null);

    [Fact]
    public void A_chave_criada_aqui_abre_so_com_a_senha_e_nunca_e_sobrescrita()
    {
        Assert.Throws<InvalidOperationException>(() => AssinaturaDaPasta.CriarChave("fraca"));
        string keyId = AssinaturaDaPasta.CriarChave("Senha-Forte-2026!");
        Assert.Matches("^[0-9a-f]{16}$", keyId);
        Assert.Contains("ENCRYPTED PRIVATE KEY", File.ReadAllText(AssinaturaDaPasta.ArquivoDaPrivada), StringComparison.Ordinal);
        Assert.Throws<InvalidOperationException>(() => AssinaturaDaPasta.CriarChave("Outra-Senha-Forte-2026!"));
        Assert.Null(AssinaturaDaPasta.AbrirChave("Senha-Errada-2026!"));
        using var chave = AssinaturaDaPasta.AbrirChave("Senha-Forte-2026!");
        Assert.NotNull(chave);
        Assert.Equal(keyId, AssinaturaDaPasta.KeyId(chave!));
    }

    [Fact]
    public void So_assina_o_manifesto_desta_pasta_e_a_assinatura_passa_na_conferencia_do_Agent()
    {
        JsonObject manifesto = Manifesto();
        AssinaturaDaPasta.ConferirComAPasta(manifesto, _dev);
        // O Portal mandou outro módulo, ou a pasta mudou: a janela não assina.
        Assert.Throws<InvalidOperationException>(() => AssinaturaDaPasta.ConferirComAPasta(Manifesto("outro"), _dev));
        File.AppendAllText(Path.Combine(_dev, "eco", "__main__.py"), "# mudou\n");
        Assert.Throws<InvalidOperationException>(() => AssinaturaDaPasta.ConferirComAPasta(manifesto, _dev));

        manifesto = Manifesto();
        using var cadeia = new PublicacaoDeTeste();
        JsonObject envelope = AssinaturaDaPasta.Assinar(manifesto, cadeia.Conteudo);
        DateTimeOffset agora = DateTimeOffset.UtcNow;
        DeclaracaoVerificada declarada = new VerificadorDePublicacao(cadeia.RaizPem, TimeProvider.System).VerificarDeclaracao(cadeia.Declaracao(agora.AddMinutes(-5)), 0);
        ManifestoVerificado verificado = VerificadorDePublicacao.VerificarManifesto(Encoding.UTF8.GetBytes(envelope.ToJsonString()), declarada, null);
        VersaoInstalada.ConferirIdentidade(verificado.Manifesto, TipoDePublicacao.Pasta, "biason.eco-local-maq65", "1.0.0-pasta.1");
        Assert.Equal(PublicacaoDeTeste.KeyId(cadeia.Conteudo), verificado.AssinadoPor);
        Assert.Equal(AssinaturaDaPasta.HashDoManifesto(manifesto), verificado.DigestSha256Hex);

        // O Rodar da pasta assinada: a pasta de agora é a assinada; arquivo a mais ou mudado, não roda.
        JsonObject paraAJanela = Execucao.Tentativa.PastaAssinadaParaAJanela(verificado.Manifesto);
        RodadasLocais.ConferirComOAssinado(_dev, paraAJanela["arquivos"] as JsonArray);
        RodadasLocais.ComandoLocal comando = RodadasLocais.MontarDaEntrada(_dev, paraAJanela["entrada"] as JsonObject);
        Assert.Equal(["-X", "utf8", "-m", "eco"], comando.Argumentos);
        File.WriteAllText(Path.Combine(_dev, "eco", "intruso.py"), "x");
        Assert.Throws<InvalidOperationException>(() => RodadasLocais.ConferirComOAssinado(_dev, paraAJanela["arquivos"] as JsonArray));
    }
}

[CollectionDefinition("PastaDasChaves", DisableParallelization = true)]
public sealed class ColecaoDaPastaDasChaves;
