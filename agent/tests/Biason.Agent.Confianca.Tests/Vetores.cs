using System.Globalization;
using System.Text;
using System.Text.Json;

namespace Biason.Agent.Confianca.Tests;

/// <summary>
/// Os vetores de <c>contracts/</c>, lidos direto da pasta do repositório (sem cópia). A raiz do repositório é
/// achada subindo a partir da pasta do teste até achar <c>contracts/</c>.
/// </summary>
internal static class Vetores
{
    public static string RaizDoRepositorio { get; } = AcharRaizDoRepositorio();

    public static JsonElement Release { get; } = LerJson("contracts", "release", "v1", "test-vectors.json");

    public static JsonElement Cadastro { get; } = LerJson("contracts", "enrollment", "v1", "test-vectors.json");

    public static string Caminho(params string[] partes) => Path.Combine([RaizDoRepositorio, .. partes]);

    public static JsonElement LerJson(params string[] partes)
    {
        byte[] conteudo = File.ReadAllBytes(Caminho(partes));
        using JsonDocument documento = JsonDocument.Parse(conteudo);
        return documento.RootElement.Clone();
    }

    /// <summary>Os itens de uma lista dos vetores, por exemplo <c>Itens(Release, "jcs", "vetores")</c>.</summary>
    public static IEnumerable<JsonElement> Itens(JsonElement raiz, params string[] caminho)
    {
        JsonElement atual = raiz;
        foreach (string parte in caminho)
        {
            atual = atual.GetProperty(parte);
        }

        return atual.EnumerateArray();
    }

    /// <summary>O item cujo campo <paramref name="campo"/> vale <paramref name="valor"/> (tem de ser um só).</summary>
    public static JsonElement Item(JsonElement raiz, string campo, string valor, params string[] caminho) =>
        Itens(raiz, caminho).Single(item => item.GetProperty(campo).GetString() == valor);

    public static TheoryData<string> Valores(JsonElement raiz, string campo, params string[] caminho) =>
        new(Itens(raiz, caminho).Select(item => item.GetProperty(campo).GetString()!));

    /// <summary>Os bytes do JSON como estão no arquivo de vetores (mesma ordem, escapes e espaços).</summary>
    public static byte[] BytesDoJson(this JsonElement elemento) => Encoding.UTF8.GetBytes(elemento.GetRawText());

    public static string Texto(this JsonElement elemento, string campo) => elemento.GetProperty(campo).GetString()!;

    public static string? TextoOuNull(this JsonElement elemento, string campo)
    {
        JsonElement valor = elemento.GetProperty(campo);
        return valor.ValueKind == JsonValueKind.Null ? null : valor.GetString();
    }

    public static DateTimeOffset Data(string texto) =>
        DateTimeOffset.ParseExact(texto, "yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal);

    private static string AcharRaizDoRepositorio()
    {
        DirectoryInfo? pasta = new(AppContext.BaseDirectory);
        while (pasta is not null && !Directory.Exists(Path.Combine(pasta.FullName, "contracts")))
        {
            pasta = pasta.Parent;
        }

        return pasta?.FullName ?? throw new InvalidOperationException($"não achei contracts/ subindo a partir de {AppContext.BaseDirectory}");
    }
}

/// <summary>Relógio parado num instante: o "agora" dos casos.</summary>
internal sealed class RelogioFixo(DateTimeOffset agora) : TimeProvider
{
    public override DateTimeOffset GetUtcNow() => agora;
}
