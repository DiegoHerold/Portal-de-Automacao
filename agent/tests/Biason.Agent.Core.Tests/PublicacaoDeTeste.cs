using System.Globalization;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Uma cadeia de confiança DE TESTE (raiz, chave <c>agent</c> e chave <c>conteudo</c>) e versões do Portal Biason
/// assinadas com ela, no formato de <c>contracts/release/v1</c> (o mesmo que <c>tools/publicacao</c> gera).
/// </summary>
internal sealed class PublicacaoDeTeste : IDisposable
{
    public const string Chave = "portal-biason";

    public ECDsa Raiz { get; } = ECDsa.Create(ECCurve.NamedCurves.nistP256);

    public ECDsa Agent { get; } = ECDsa.Create(ECCurve.NamedCurves.nistP256);

    public ECDsa Conteudo { get; } = ECDsa.Create(ECCurve.NamedCurves.nistP256);

    public string RaizPem => Raiz.ExportSubjectPublicKeyInfoPem();

    public static string KeyId(ECDsa chave) => Convert.ToHexStringLower(SHA256.HashData(chave.ExportSubjectPublicKeyInfo()))[..16];

    public static string Data(DateTimeOffset quando) => quando.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);

    public static string Assinar(ECDsa chave, JsonNode documento)
    {
        byte[] jcs = Jcs.Canonicalizar(Encoding.UTF8.GetBytes(documento.ToJsonString()));
        byte[] assinatura = chave.SignData(jcs, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
        return Convert.ToBase64String(assinatura).TrimEnd('=').Replace('+', '-').Replace('/', '_');
    }

    /// <summary>A declaração das duas chaves, assinada pela raiz.</summary>
    public byte[] Declaracao(DateTimeOffset emitidaEm, long sequencia = 1)
    {
        var corpo = new JsonObject
        {
            ["formato"] = "biason-chaves/1",
            ["emitida_em"] = Data(emitidaEm),
            ["valida_ate"] = Data(emitidaEm.AddDays(365)),
            ["sequencia"] = sequencia,
            ["chaves"] = new JsonArray(
                new JsonObject { ["key_id"] = KeyId(Agent), ["papel"] = "agent", ["chave_publica"] = Agent.ExportSubjectPublicKeyInfoPem() },
                new JsonObject { ["key_id"] = KeyId(Conteudo), ["papel"] = "conteudo", ["chave_publica"] = Conteudo.ExportSubjectPublicKeyInfoPem() }),
        };
        var documento = new JsonObject
        {
            ["declaracao"] = corpo,
            ["assinatura"] = new JsonObject { ["key_id"] = KeyId(Raiz), ["alg"] = "ES256", ["assinatura"] = Assinar(Raiz, corpo) },
        };
        return Encoding.UTF8.GetBytes(documento.ToJsonString());
    }

    /// <summary>Uma versão de automação (tipo <c>automacao</c>, assinada pela chave de conteúdo) com a entrada dada.</summary>
    public (byte[] Envelope, byte[] Pacote) Automacao(string chaveDaAutomacao, string versao, IReadOnlyDictionary<string, byte[]> arquivos, JsonObject entrada) =>
        Versao(versao, arquivos, chave: Conteudo, tipo: "automacao", chaveDoManifesto: chaveDaAutomacao, entrada: entrada);

    /// <summary>O pacote (ZIP) e o envelope assinado de uma versão com estes arquivos.</summary>
    public (byte[] Envelope, byte[] Pacote) Versao(
        string versao,
        IReadOnlyDictionary<string, byte[]> arquivos,
        string versaoMinima = "0.0.0",
        ECDsa? chave = null,
        Action<JsonObject>? mexerDepoisDeAssinar = null,
        string tipo = "agent",
        string chaveDoManifesto = Chave,
        JsonObject? entrada = null)
    {
        using var memoria = new MemoryStream();
        using (var zip = new ZipArchive(memoria, ZipArchiveMode.Create, leaveOpen: true))
        {
            foreach ((string caminho, byte[] conteudo) in arquivos.OrderBy(a => a.Key, StringComparer.Ordinal))
            {
                using Stream fluxo = zip.CreateEntry(caminho).Open();
                fluxo.Write(conteudo);
            }
        }

        byte[] pacote = memoria.ToArray();
        var lista = new JsonArray();
        foreach ((string caminho, byte[] conteudo) in arquivos.OrderBy(a => a.Key, StringComparer.Ordinal))
        {
            lista.Add(new JsonObject { ["caminho"] = caminho, ["sha256"] = Convert.ToHexStringLower(SHA256.HashData(conteudo)), ["tamanho"] = conteudo.Length });
        }

        var manifesto = new JsonObject
        {
            ["formato"] = "biason-release/1",
            ["tipo"] = tipo,
            ["chave"] = chaveDoManifesto,
            ["versao"] = versao,
            ["versao_minima"] = versaoMinima,
            ["publicado_em"] = "2026-11-30T12:00:00Z",
            ["pacote"] = new JsonObject { ["sha256"] = Convert.ToHexStringLower(SHA256.HashData(pacote)), ["tamanho"] = pacote.Length },
            ["arquivos"] = lista,
        };
        if (entrada is not null)
        {
            manifesto["entrada"] = entrada.DeepClone();
        }
        ECDsa quem = chave ?? Agent;
        string assinatura = Assinar(quem, manifesto);
        mexerDepoisDeAssinar?.Invoke(manifesto);
        var envelope = new JsonObject
        {
            ["manifesto"] = manifesto,
            ["assinaturas"] = new JsonArray(new JsonObject { ["key_id"] = KeyId(quem), ["alg"] = "ES256", ["assinatura"] = assinatura }),
        };
        return (Encoding.UTF8.GetBytes(envelope.ToJsonString()), pacote);
    }

    /// <summary>A versão já preparada no disco, como o núcleo deixa: <c>versoes\&lt;v&gt;\</c> com o envelope, a declaração e <c>nucleo\</c>.</summary>
    public string NoDisco(string dados, string versao, DateTimeOffset declaradaEm, IReadOnlyDictionary<string, byte[]>? arquivos = null)
    {
        arquivos ??= Arquivos(versao);
        (byte[] envelope, _) = Versao(versao, arquivos);
        string pasta = Path.Combine(dados, "versoes", versao);
        foreach ((string caminho, byte[] conteudo) in arquivos)
        {
            string destino = Path.Combine(pasta, "nucleo", caminho.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(destino)!);
            File.WriteAllBytes(destino, conteudo);
        }

        File.WriteAllBytes(Path.Combine(pasta, "manifesto-assinado.json"), envelope);
        File.WriteAllBytes(Path.Combine(pasta, "declaracao.json"), Declaracao(declaradaEm));
        return pasta;
    }

    public static Dictionary<string, byte[]> Arquivos(string versao) => new(StringComparer.Ordinal)
    {
        ["PortalBiason.Nucleo.exe"] = Encoding.ASCII.GetBytes($"MZ nucleo {versao}"),
        ["runtimes/e_sqlite3.dll"] = Encoding.ASCII.GetBytes($"sqlite {versao}"),
    };

    public void Dispose()
    {
        Raiz.Dispose();
        Agent.Dispose();
        Conteudo.Dispose();
    }
}
