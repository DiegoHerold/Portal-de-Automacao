using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A assinatura com uma senha só (ADR-043). Na primeira vez que alguém assina uma pasta neste PC, a janela cria a raiz e
/// as chaves <c>agent</c> e <c>conteudo</c>, todas cifradas com a mesma senha forte em
/// <c>%USERPROFILE%\Portal Biason - chaves\</c> (PKCS#8 PBES2, o formato da <c>tools/raiz</c> e da <c>tools/publicacao</c>),
/// e a raiz assina a declaração de chaves (<c>biason-chaves/1</c>) que o Portal recebe. Depois, só a senha. A mesma conta
/// renova a declaração quando faltam 30 dias, mantendo as chaves que a raiz deste PC já declarava.
/// </summary>
public static class ConfiguracaoDaAssinatura
{
    public const int ValidadeEmDias = 365;
    public const int DiasParaRenovar = 30;
    public const int MaximoDeChaves = 8;

    public static readonly string[] Papeis = ["raiz", "agent", "conteudo"];

    public static string Privada(string papel) =>
        Path.Combine(AssinaturaDaPasta.PastaDasChaves, papel == "raiz" ? "raiz-privada.pem" : $"chave-{papel}-privada.pem");

    public static string Publica(string papel) =>
        Path.Combine(AssinaturaDaPasta.PastaDasChaves, papel == "raiz" ? "raiz.pem" : $"chave-{papel}.pem");

    /// <summary>Nenhuma chave neste PC ainda: a senha é nova (pedida duas vezes, forte).</summary>
    public static bool Primeira => Papeis.All(p => !File.Exists(Privada(p)));

    public enum Passo
    {
        /// <summary>A chave de conteúdo deste PC está na declaração vigente, que ainda vale por mais de 30 dias.</summary>
        Pronto,

        /// <summary>Falta a raiz, a declaração, a chave deste PC nela, ou a declaração vence logo: a senha resolve.</summary>
        Configurar,

        /// <summary>A raiz do Portal é de outro PC e a chave deste não está declarada: quem tem a raiz declara.</summary>
        SemARaiz,
    }

    /// <summary>O <c>key_id</c> da chave pública deste PC (<c>null</c> se não existe).</summary>
    public static string? KeyIdLocal(string papel)
    {
        string arquivo = Publica(papel);
        if (!File.Exists(arquivo))
        {
            return null;
        }

        using var chave = ECDsa.Create();
        chave.ImportFromPem(File.ReadAllText(arquivo, Encoding.ASCII));
        return AssinaturaDaPasta.KeyId(chave);
    }

    /// <summary>O que falta, pela situação do Portal (<c>GET /janela/{agent}/assinatura</c>).</summary>
    public static Passo Avaliar(JsonObject situacao)
    {
        string? raizDoPortal = Texto(situacao["raiz"]?["key_id"]);
        bool raizNestePc = raizDoPortal is null || (raizDoPortal == KeyIdLocal("raiz") && File.Exists(Privada("raiz")));
        var declaracao = situacao["declaracao"] as JsonObject;
        string? conteudo = KeyIdLocal("conteudo");
        bool declarada = conteudo is not null && declaracao?["valida"]?.GetValue<bool>() == true
            && (declaracao["chaves"] as JsonArray ?? []).Any(c => Texto(c?["key_id"]) == conteudo && Texto(c?["papel"]) == "conteudo");
        long dias = Inteiro(declaracao?["dias_restantes"]) ?? 0;
        if (declarada && (dias > DiasParaRenovar || !raizNestePc))
        {
            return Passo.Pronto;
        }

        return raizNestePc ? Passo.Configurar : Passo.SemARaiz;
    }

    public sealed class SenhaNaoConfere : Exception
    {
        public SenhaNaoConfere() : base("A senha não confere.")
        {
        }
    }

    /// <summary>A declaração assinada, a raiz pública e a chave de conteúdo já aberta (para assinar a pasta em seguida).</summary>
    public sealed record Feito(JsonObject Corpo, ECDsa Conteudo);

    /// <summary>
    /// Abre com a senha o que já existe (senha errada: <see cref="SenhaNaoConfere"/>, nada é criado), cria o que falta
    /// com a mesma senha e assina a declaração: as chaves que a raiz deste PC já declarava mais as deste PC, com a
    /// sequência que o Portal disse. Devolve <c>{raiz_pem, declaracao}</c> para o Portal.
    /// </summary>
    public static Feito Configurar(JsonObject situacao, string senha, DateTimeOffset agora)
    {
        if (Primeira && AssinaturaDaPasta.ProblemaDaSenha(senha) is { } problema)
        {
            throw new InvalidOperationException(problema);
        }

        var abertas = new Dictionary<string, ECDsa>();
        try
        {
            foreach (string papel in Papeis.Where(p => File.Exists(Privada(p))))
            {
                abertas[papel] = Abrir(papel, senha) ?? throw new SenhaNaoConfere();
            }

            foreach (string papel in Papeis.Where(p => !abertas.ContainsKey(p)))
            {
                abertas[papel] = Criar(papel, senha);
            }

            foreach (string papel in Papeis.Where(p => !File.Exists(Publica(p))))
            {
                File.WriteAllText(Publica(papel), PemPublica(abertas[papel]), Encoding.ASCII);
            }

            ECDsa raiz = abertas["raiz"];
            string raizKeyId = AssinaturaDaPasta.KeyId(raiz);
            var chaves = new JsonArray();
            var vistas = new HashSet<string>();
            void Incluir(string keyId, string papel, string pem)
            {
                if (vistas.Add(keyId))
                {
                    chaves.Add(new JsonObject { ["key_id"] = keyId, ["papel"] = papel, ["chave_publica"] = pem });
                }
            }

            if (situacao["declaracao"] is JsonObject vigente && Texto(vigente["raiz_key_id"]) == raizKeyId)
            {
                foreach (JsonNode? c in vigente["chaves"] as JsonArray ?? [])
                {
                    if (Texto(c?["key_id"]) is { } k && Texto(c?["papel"]) is { } p && Texto(c?["chave_publica"]) is { } pem)
                    {
                        Incluir(k, p, pem);
                    }
                }
            }

            foreach (string papel in new[] { "agent", "conteudo" })
            {
                Incluir(AssinaturaDaPasta.KeyId(abertas[papel]), papel, PemPublica(abertas[papel]));
            }

            if (chaves.Count > MaximoDeChaves)
            {
                throw new InvalidOperationException($"A declaração passaria de {MaximoDeChaves} chaves: use a tools/raiz para escolher quais ficam.");
            }

            DateTimeOffset emitida = new(agora.UtcDateTime.Ticks - (agora.UtcDateTime.Ticks % TimeSpan.TicksPerSecond), TimeSpan.Zero);
            var corpo = new JsonObject
            {
                ["formato"] = "biason-chaves/1",
                ["emitida_em"] = Data(emitida),
                ["valida_ate"] = Data(emitida.AddDays(ValidadeEmDias)),
                ["sequencia"] = Inteiro(situacao["proxima_sequencia"]) ?? 1,
                ["chaves"] = chaves,
            };
            var declaracao = new JsonObject
            {
                ["declaracao"] = corpo,
                ["assinatura"] = new JsonObject { ["key_id"] = raizKeyId, ["alg"] = "ES256", ["assinatura"] = AssinarJcs(raiz, corpo) },
            };
            ECDsa conteudo = abertas["conteudo"];
            abertas.Remove("conteudo");
            return new Feito(new JsonObject { ["raiz_pem"] = PemPublica(raiz), ["declaracao"] = declaracao }, conteudo);
        }
        finally
        {
            foreach (ECDsa chave in abertas.Values)
            {
                chave.Dispose();
            }
        }
    }

    /// <summary>PEM SPKI com LF e quebra no fim: o mesmo texto que o Portal grava (<c>pem_da_chave</c>).</summary>
    public static string PemPublica(ECDsa chave) => chave.ExportSubjectPublicKeyInfoPem().Replace("\r\n", "\n") + "\n";

    /// <summary>ES256 sobre o JCS, em P1363 e base64url sem padding (o formato do contrato).</summary>
    public static string AssinarJcs(ECDsa chave, JsonObject documento)
    {
        byte[] canonico = Jcs.Canonicalizar(Encoding.UTF8.GetBytes(documento.ToJsonString()));
        byte[] assinatura = chave.SignData(canonico, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
        return Convert.ToBase64String(assinatura).TrimEnd('=').Replace('+', '-').Replace('/', '_');
    }

    private static ECDsa Criar(string papel, string senha)
    {
        if (File.Exists(Privada(papel)))
        {
            throw new InvalidOperationException($"Já existe {Privada(papel)}: nada foi sobrescrito.");
        }

        var chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var parametros = new PbeParameters(PbeEncryptionAlgorithm.Aes256Cbc, HashAlgorithmName.SHA256, AssinaturaDaPasta.IteracoesDaSenha);
        Directory.CreateDirectory(AssinaturaDaPasta.PastaDasChaves);
        using (var saida = new FileStream(Privada(papel), FileMode.CreateNew, FileAccess.Write))
        {
            saida.Write(Encoding.ASCII.GetBytes(chave.ExportEncryptedPkcs8PrivateKeyPem(senha, parametros) + "\n"));
        }

        File.WriteAllText(Publica(papel), PemPublica(chave), Encoding.ASCII);
        return chave;
    }

    private static ECDsa? Abrir(string papel, string senha)
    {
        var chave = ECDsa.Create();
        try
        {
            chave.ImportFromEncryptedPem(File.ReadAllText(Privada(papel), Encoding.ASCII), senha);
            return chave;
        }
        catch (CryptographicException)
        {
            chave.Dispose();
            return null;
        }
    }

    private static string Data(DateTimeOffset momento) =>
        momento.UtcDateTime.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);

    private static string? Texto(JsonNode? no) => no is JsonValue v && v.TryGetValue(out string? s) ? s : null;

    private static long? Inteiro(JsonNode? no) =>
        no is not JsonValue v ? null : v.TryGetValue(out long l) ? l : v.TryGetValue(out int i) ? i : null;
}
