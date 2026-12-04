using System.Text.Json.Nodes;

namespace Biason.Agent.Core.Tests;

/// <summary>Os arquivos de <c>contracts/</c>, lidos direto do repositório (sem cópia), e uma pasta temporária por teste.</summary>
internal static class Contratos
{
    public static string Raiz { get; } = AcharRaiz();

    public static JsonNode Ler(params string[] partes)
    {
        string caminho = Path.Combine([Raiz, "contracts", .. partes]);
        return JsonNode.Parse(File.ReadAllText(caminho)) ?? throw new InvalidOperationException(caminho);
    }

    /// <summary>Os exemplos válidos de uma direção: <c>(nome do arquivo, envelope)</c>.</summary>
    public static IEnumerable<(string Nome, JsonObject Mensagem)> Exemplos(string validos, string direcao)
    {
        string pasta = Path.Combine(Raiz, "contracts", "examples", validos, direcao);
        foreach (string arquivo in Directory.GetFiles(pasta, "*.json").Order(StringComparer.Ordinal))
        {
            JsonObject exemplo = JsonNode.Parse(File.ReadAllText(arquivo))!.AsObject();
            yield return (Path.GetFileName(arquivo), exemplo["mensagem"]!.AsObject());
        }
    }

    private static string AcharRaiz()
    {
        DirectoryInfo? pasta = new(AppContext.BaseDirectory);
        while (pasta is not null && !Directory.Exists(Path.Combine(pasta.FullName, "contracts")))
        {
            pasta = pasta.Parent;
        }

        return pasta?.FullName ?? throw new InvalidOperationException("contracts/ não encontrado acima da pasta do teste");
    }
}

/// <summary>Pasta temporária apagada no fim do teste (nunca a pasta real do Agent).</summary>
internal sealed class PastaTemporaria : IDisposable
{
    public PastaTemporaria()
    {
        Caminho = Path.Combine(Path.GetTempPath(), "biason-agent-testes", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(Caminho);
    }

    public string Caminho { get; }

    public void Dispose()
    {
        Microsoft.Data.Sqlite.SqliteConnection.ClearAllPools();
        try
        {
            Directory.Delete(Caminho, recursive: true);
        }
        catch (IOException)
        {
        }
    }
}

/// <summary>Relógio parado que o teste avança na mão.</summary>
internal sealed class RelogioDeTeste : TimeProvider
{
    private DateTimeOffset _agora;
    private long _timestamp;

    public RelogioDeTeste(DateTimeOffset agora)
    {
        _agora = agora;
    }

    public override DateTimeOffset GetUtcNow() => _agora;
    public override long GetTimestamp() => _timestamp;
    public override long TimestampFrequency => TimeSpan.TicksPerSecond;

    public void Avancar(TimeSpan quanto)
    {
        _agora += quanto;
        _timestamp += quanto.Ticks;
    }
}
