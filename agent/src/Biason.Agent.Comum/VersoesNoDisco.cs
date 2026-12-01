using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;

namespace Biason.Agent.Comum;

/// <summary>Uma versão que voltou para a anterior: não é tentada de novo nesta máquina.</summary>
/// <param name="Codigo">NUCLEO_CAIU, NUCLEO_NAO_CONECTOU, NUCLEO_TRAVOU ou NUCLEO_ALTERADO.</param>
public sealed record VersaoRuim(string Versao, string Codigo, DateTimeOffset Em);

/// <summary>
/// O ponteiro da versão do núcleo (<c>estado\versao.json</c>). Quem escreve é o vigia; o núcleo só lê.
/// </summary>
/// <param name="Atual">A versão de <c>versoes\</c> que sobe; null: o núcleo que veio no instalador.</param>
/// <param name="Anterior">Para onde voltar se a atual falhar; null: o núcleo do instalador.</param>
/// <param name="ObservandoDesde">Desde quando a atual está em observação; null: já confirmada.</param>
/// <param name="Conectou">A atual já conectou ao Portal durante a observação.</param>
public sealed record PonteiroDaVersao(
    string? Atual,
    string? Anterior,
    DateTimeOffset? ObservandoDesde,
    bool Conectou,
    IReadOnlyList<VersaoRuim> Ruins)
{
    public static readonly PonteiroDaVersao Vazio = new(null, null, null, false, []);

    public bool EmObservacao => Atual is not null && ObservandoDesde is not null;

    public VersaoRuim? Ruim(string versao) => Ruins.FirstOrDefault(r => r.Versao == versao);
}

/// <summary>
/// Os arquivos da troca de versão (Fase 4), em <c>ProgramData\Portal Biason</c>:
/// <list type="bullet">
/// <item><c>versoes\&lt;v&gt;\</c>: envelope, declaração e <c>nucleo\</c> de cada versão preparada;</item>
/// <item><c>estado\versao.json</c>: o ponteiro (<see cref="PonteiroDaVersao"/>);</item>
/// <item><c>estado\proxima-versao.json</c>: o núcleo pede a troca e sai com <see cref="CodigosDeSaida.TrocarDeVersao"/>;</item>
/// <item><c>estado\conectou</c>: o núcleo marca a versão e a hora em que conectou ao Portal (a observação usa).</item>
/// </list>
/// Tudo é gravado de uma vez (<see cref="ArquivoAtomico"/>): processo morto no meio deixa o arquivo antigo ou o novo.
/// </summary>
public static partial class VersoesNoDisco
{
    public const string NomeDoNucleo = "PortalBiason.Nucleo.exe";

    public static string PastaDasVersoes(string dados) => Path.Combine(dados, "versoes");

    public static string PastaDaVersao(string dados, string versao) => Path.Combine(PastaDasVersoes(dados), NomeSeguro(versao));

    public static string NucleoDaVersao(string dados, string versao) => Path.Combine(PastaDaVersao(dados, versao), "nucleo", NomeDoNucleo);

    public static string PastaDosRecebidos(string dados) => Path.Combine(dados, "recebidos");

    private static string ArquivoDoPonteiro(string dados) => Path.Combine(dados, "estado", "versao.json");

    private static string ArquivoDaProxima(string dados) => Path.Combine(dados, "estado", "proxima-versao.json");

    private static string ArquivoDoConectou(string dados) => Path.Combine(dados, "estado", "conectou");

    private static string ArquivoDoAutoTeste(string dados) => Path.Combine(dados, "estado", "auto-teste");

    /// <summary>Versão serve de nome de pasta: SemVer sem <c>+</c> (letras, números, ponto e hífen).</summary>
    public static bool NomeValido(string? versao) => versao is not null && versao.Length <= 64 && Nome().IsMatch(versao) && !versao.Contains("..", StringComparison.Ordinal);

    private static string NomeSeguro(string versao)
    {
        return NomeValido(versao) ? versao : throw new ArgumentException($"versão inválida para nome de pasta: {versao}", nameof(versao));
    }

    public static PonteiroDaVersao LerPonteiro(string dados)
    {
        JsonObject? lido = LerJson(ArquivoDoPonteiro(dados));
        if (lido is null)
        {
            return PonteiroDaVersao.Vazio;
        }

        var ruins = new List<VersaoRuim>();
        if (lido["ruins"] is JsonArray lista)
        {
            foreach (JsonNode? item in lista)
            {
                if (Texto(item, "versao") is { } versao && NomeValido(versao) && Texto(item, "codigo") is { } codigo)
                {
                    ruins.Add(new VersaoRuim(versao, codigo, Tempo.Ler(Texto(item, "em")) ?? DateTimeOffset.UnixEpoch));
                }
            }
        }

        string? atual = Texto(lido, "atual");
        string? anterior = Texto(lido, "anterior");
        return new PonteiroDaVersao(
            NomeValido(atual) ? atual : null,
            NomeValido(anterior) ? anterior : null,
            Tempo.Ler(Texto(lido, "observando_desde")),
            lido["conectou"] is JsonValue conectou && conectou.TryGetValue(out bool c) && c,
            ruins);
    }

    public static void GravarPonteiro(string dados, PonteiroDaVersao ponteiro)
    {
        var ruins = new JsonArray();
        foreach (VersaoRuim ruim in ponteiro.Ruins.TakeLast(20))
        {
            ruins.Add(new JsonObject { ["versao"] = ruim.Versao, ["codigo"] = ruim.Codigo, ["em"] = Tempo.Formatar(ruim.Em) });
        }

        var json = new JsonObject
        {
            ["atual"] = ponteiro.Atual,
            ["anterior"] = ponteiro.Anterior,
            ["observando_desde"] = ponteiro.ObservandoDesde is { } desde ? Tempo.Formatar(desde) : null,
            ["conectou"] = ponteiro.Conectou,
            ["ruins"] = ruins,
        };
        ArquivoAtomico.GravarTexto(ArquivoDoPonteiro(dados), json.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
    }

    public static string? LerProxima(string dados)
    {
        string? versao = Texto(LerJson(ArquivoDaProxima(dados)), "versao");
        return NomeValido(versao) ? versao : null;
    }

    public static void PedirTroca(string dados, string versao)
    {
        ArquivoAtomico.GravarTexto(ArquivoDaProxima(dados), new JsonObject { ["versao"] = NomeSeguro(versao) }.ToJsonString());
    }

    public static void ApagarProxima(string dados)
    {
        File.Delete(ArquivoDaProxima(dados));
    }

    public static void MarcarConectou(string dados, string versao, DateTimeOffset em)
    {
        ArquivoAtomico.GravarTexto(ArquivoDoConectou(dados), $"{versao} {Tempo.Formatar(em)}");
    }

    public static (string Versao, DateTimeOffset Em)? LerConectou(string dados)
    {
        try
        {
            string[] partes = File.ReadAllText(ArquivoDoConectou(dados)).Trim().Split(' ');
            return partes.Length == 2 && Tempo.Ler(partes[1]) is { } em ? (partes[0], em) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    /// <summary>
    /// O resultado do eco (a automação de certificação) que esta versão do núcleo rodou: o vigia volta para a anterior se
    /// a versão em observação falhou no auto-teste (plano, seção 9.2).
    /// </summary>
    public static void MarcarAutoTeste(string dados, string versao, bool ok, DateTimeOffset em)
    {
        ArquivoAtomico.GravarTexto(ArquivoDoAutoTeste(dados), $"{NomeSeguro(versao)} {(ok ? "ok" : "falhou")} {Tempo.Formatar(em)}");
    }

    public static (string Versao, bool Ok, DateTimeOffset Em)? LerAutoTeste(string dados)
    {
        try
        {
            string[] partes = File.ReadAllText(ArquivoDoAutoTeste(dados)).Trim().Split(' ');
            return partes.Length == 3 && partes[1] is "ok" or "falhou" && Tempo.Ler(partes[2]) is { } em ? (partes[0], partes[1] == "ok", em) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private static JsonObject? LerJson(string caminho)
    {
        try
        {
            if (!File.Exists(caminho) || new FileInfo(caminho).Length > 64 * 1024)
            {
                return null;
            }

            return JsonNode.Parse(File.ReadAllBytes(caminho)) as JsonObject;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            return null;
        }
    }

    private static string? Texto(JsonNode? no, string campo)
    {
        return no is JsonObject objeto && objeto[campo] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;
    }

    [GeneratedRegex("^[0-9A-Za-z][0-9A-Za-z.-]*$")]
    private static partial Regex Nome();
}

/// <summary>Códigos de saída do núcleo que o vigia entende.</summary>
public static class CodigosDeSaida
{
    /// <summary>O núcleo preparou uma versão nova (<c>estado\proxima-versao.json</c>): o vigia troca e sobe já, sem espera.</summary>
    public const int TrocarDeVersao = 3;
}
