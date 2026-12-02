using Biason.Agent.Bandeja;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 5b: as pastas locais ficam só na máquina, por Agent; a página do Portal só liga a automação a uma pasta que a
/// pessoa escolheu (o código da seleção vale uma vez) e nunca diz um caminho.
/// </summary>
public sealed class PastasLocaisTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    public void Dispose() => _pasta.Dispose();

    [Fact]
    public void Pasta_escolhida_liga_uma_vez_e_o_caminho_fica_so_na_maquina()
    {
        string eco = Path.Combine(_pasta.Caminho, "eco-dev");
        Directory.CreateDirectory(eco);
        File.WriteAllText(Path.Combine(eco, "automation.yaml"), "id: biason.eco\nname: Eco\n");
        var pastas = new PastasLocais(Path.Combine(_pasta.Caminho, "estado", "pastas.json"));

        PastasLocais.Lida lida = pastas.Ler(eco);
        Assert.Equal("eco-dev", lida.Nome);
        Assert.Contains("biason.eco", lida.Manifesto, StringComparison.Ordinal);

        pastas.Lembrar("agt_1", lida.Selecao, 42);
        Assert.Equal(Path.GetFullPath(eco), pastas.Caminho("agt_1", 42));
        Assert.Null(pastas.Caminho("agt_2", 42)); // outro Agent (outro Portal) não vê
        Assert.Throws<InvalidOperationException>(() => pastas.Lembrar("agt_1", lida.Selecao, 43)); // a seleção vale uma vez
        Assert.Throws<InvalidOperationException>(() => pastas.Lembrar("agt_1", "selecao-inventada", 44));

        // Outra instância (o ícone reaberto) lê o mesmo arquivo.
        var depois = new PastasLocais(Path.Combine(_pasta.Caminho, "estado", "pastas.json"));
        var listadas = depois.Listar("agt_1");
        Assert.Single(listadas);
        Assert.Equal(42, listadas[0]!["automation_id"]!.GetValue<long>());
        Assert.True(listadas[0]!["existe"]!.GetValue<bool>());

        File.Delete(Path.Combine(eco, "automation.yaml"));
        Assert.False(depois.Listar("agt_1")[0]!["existe"]!.GetValue<bool>());
        depois.Esquecer("agt_1", 42);
        Assert.Empty(depois.Listar("agt_1"));
    }

    [Fact]
    public void Publicar_empacota_o_codigo_sem_ambiente_cache_nem_env()
    {
        string dev = Path.Combine(_pasta.Caminho, "dev");
        foreach (string pasta in new[] { "eco", ".git", ".venv/Lib", "eco/__pycache__", "node_modules/x" })
        {
            Directory.CreateDirectory(Path.Combine(dev, pasta));
        }

        foreach (string arquivo in new[] { "automation.yaml", "eco/__init__.py", "eco/principal.py", "requirements.txt", ".env", ".env.local",
                     ".git/config", ".venv/Lib/x.py", "eco/__pycache__/principal.pyc", "eco/velho.pyc", "node_modules/x/a.js" })
        {
            File.WriteAllText(Path.Combine(dev, arquivo), arquivo == "automation.yaml" ? "id: biason.eco\n" : "x");
        }

        (byte[] zip, int arquivos) = PastasLocais.Empacotar(dev);
        using var lido = new System.IO.Compression.ZipArchive(new MemoryStream(zip));
        string[] nomes = [.. lido.Entries.Select(e => e.FullName).Order(StringComparer.Ordinal)];
        Assert.Equal(["automation.yaml", "eco/__init__.py", "eco/principal.py", "requirements.txt"], nomes);
        Assert.Equal(4, arquivos);

        File.Delete(Path.Combine(dev, "automation.yaml"));
        Assert.Throws<InvalidOperationException>(() => PastasLocais.Empacotar(dev));
    }

    [Fact]
    public void Pasta_sem_automation_yaml_ou_grande_demais_e_recusada()
    {
        var pastas = new PastasLocais(Path.Combine(_pasta.Caminho, "pastas.json"));
        Assert.Throws<InvalidOperationException>(() => pastas.Ler(_pasta.Caminho));
        File.WriteAllText(Path.Combine(_pasta.Caminho, "automation.yaml"), new string('x', PastasLocais.LimiteDoManifesto + 1));
        Assert.Throws<InvalidOperationException>(() => pastas.Ler(_pasta.Caminho));
    }
}
