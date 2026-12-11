using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Implantacao;

/// <summary>Os valores das variáveis de ambiente de uma versão, como o Portal entregou. Só na memória.</summary>
public sealed record ValoresDoAmbiente(
    string Marca,
    IReadOnlyDictionary<string, string> Variaveis,
    IReadOnlyList<string> Faltando,
    IReadOnlyList<string> Sensiveis)
{
    public static readonly ValoresDoAmbiente Vazio = new("", new Dictionary<string, string>(), [], []);

    /// <summary>Os valores das variáveis sensíveis: o que a máscara troca por <c>***</c> no que sai do processo.</summary>
    public IEnumerable<string> ParaMascarar => Sensiveis.Where(Variaveis.ContainsKey).Select(n => Variaveis[n]);
}

/// <summary>O Portal não entregou as variáveis (fora do ar, recusou, ou a resposta veio fora do formato).</summary>
public sealed class FalhaDoAmbiente(string codigo, string detalhe) : Exception($"{codigo}: {detalhe}")
{
    public const string Indisponivel = "ENVIRONMENT_VALUES_UNAVAILABLE";
    public const string Faltando = "ENVIRONMENT_VALUES_MISSING";

    public string Codigo { get; } = codigo;

    public string Detalhe { get; } = detalhe;
}

/// <summary>
/// Agent 0.5.0: as variáveis de ambiente da automação. O estado desejado traz em <c>automations[].ambiente</c> os nomes,
/// de qual segredo vem cada valor, os segredos ainda sem valor (<c>faltando</c>) e a <c>marca</c>; os valores o Agent pede ao
/// Portal (<c>POST /agent-gateway/preparos/{chave}/{versao}/ambiente</c>) na hora dos testes de prontidão e da execução, e
/// põe só nas variáveis do processo: nunca em disco, nunca no registro (só os nomes), nunca na linha de comando.
/// <para>
/// Nome reservado (o que o Agent e o Windows usam: <c>PATH</c>, <c>PORTAL_*</c>, <c>PYTHON*</c>...) não entra: a automação não
/// troca o ambiente da plataforma.
/// </para>
/// </summary>
public static partial class AmbienteDaAutomacao
{
    public const int MaximoDoValor = 32 * 1024;

    private static readonly HashSet<string> Reservados = new(StringComparer.OrdinalIgnoreCase)
    {
        "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "USERPROFILE", "USERNAME",
        "USERDOMAIN", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "HOMEDRIVE", "HOMEPATH", "PSMODULEPATH",
        "VIRTUAL_ENV",
    };

    private static readonly string[] PrefixosReservados = ["PORTAL_", "AUTOMATION_", "PYTHON", "BIASON_"];

    /// <summary>O item pede variáveis de ambiente (o Portal entende o recurso e a versão usa alguma).</summary>
    public static bool Pede(JsonNode? item) => item?["ambiente"] is JsonObject { } a && a["variaveis"] is JsonArray { Count: > 0 };

    /// <summary>A marca do ambiente no estado desejado (64 hex), ou <c>null</c>.</summary>
    public static string? MarcaDoItem(JsonNode? item) =>
        P.Texto(item?["ambiente"], "marca") is { } marca && MarcaValida().IsMatch(marca) ? marca : null;

    /// <summary>Os segredos obrigatórios que o Portal disse estarem sem valor (a versão espera a configuração).</summary>
    public static IReadOnlyList<string> SegredosFaltando(JsonNode? item) =>
        (item?["ambiente"]?["faltando"] as JsonArray)?.Select(n => n is JsonValue v && v.TryGetValue(out string? s) ? s : null)
            .OfType<string>().Where(s => s.Length is > 0 and <= 160).Distinct(StringComparer.Ordinal).ToList() ?? [];

    /// <summary>A marca que decide se os testes valem: a da configuração com a do ambiente (valor trocado no Portal: testa de novo).</summary>
    public static string Marca(string marcaDaConfiguracao, JsonNode? item) => MarcaDoItem(item) is { } doAmbiente
        ? Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes($"{marcaDaConfiguracao}|ambiente:{doAmbiente}")))
        : marcaDaConfiguracao;

    public static bool NomeAceito(string nome) =>
        NomeValido().IsMatch(nome) && !Reservados.Contains(nome)
        && !PrefixosReservados.Any(p => nome.StartsWith(p, StringComparison.OrdinalIgnoreCase));

    /// <summary>
    /// Pede os valores ao Portal. <paramref name="para"/>: <c>teste</c> ou <c>execucao</c> (com a <paramref name="tentativa"/>).
    /// </summary>
    /// <exception cref="FalhaDoAmbiente">O Portal não entregou (o motivo, sem valor nenhum).</exception>
    public static async Task<ValoresDoAmbiente> PedirAsync(PortalHttps portal, string token, string chave, string versao, string para,
        string? tentativa, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(portal);
        var corpo = new JsonObject { ["para"] = para };
        if (tentativa is not null)
        {
            corpo["tentativa"] = tentativa;
        }

        RespostaDoPortal resposta;
        try
        {
            resposta = await portal.PostarComSessaoAsync(
                $"{PortalHttps.Base}/preparos/{Uri.EscapeDataString(chave)}/{Uri.EscapeDataString(versao)}/ambiente", token, corpo, cancelamento);
        }
        catch (PortalInalcancavel ex)
        {
            throw new FalhaDoAmbiente(FalhaDoAmbiente.Indisponivel, $"o Portal não respondeu ao pedido das variáveis de ambiente: {ex.Message}");
        }

        if (resposta.Status != HttpStatusCode.OK || resposta.Corpo is not { } dados)
        {
            string motivo = P.Texto(resposta.Corpo, "erro") is { } erro ? $": {erro}" : "";
            throw new FalhaDoAmbiente(FalhaDoAmbiente.Indisponivel,
                $"o Portal recusou o pedido das variáveis de ambiente (HTTP {(int)resposta.Status}){motivo}");
        }

        return Ler(dados);
    }

    /// <summary>A resposta do Portal, conferida: nome fora do formato ou reservado, valor grande demais ou não texto ficam de fora.</summary>
    internal static ValoresDoAmbiente Ler(JsonObject dados)
    {
        var variaveis = new Dictionary<string, string>(StringComparer.Ordinal);
        if (dados["variaveis"] is JsonObject recebidas)
        {
            foreach ((string nome, JsonNode? valor) in recebidas)
            {
                if (NomeAceito(nome) && valor is JsonValue v && v.TryGetValue(out string? texto) && texto.Length <= MaximoDoValor)
                {
                    variaveis[nome] = texto;
                }
            }
        }

        return new ValoresDoAmbiente(
            P.Texto(dados, "marca") ?? "",
            variaveis,
            Nomes(dados["faltando"]),
            Nomes(dados["sensiveis"]));
    }

    private static List<string> Nomes(JsonNode? lista) =>
        (lista as JsonArray)?.Select(n => n is JsonValue v && v.TryGetValue(out string? s) ? s : null).OfType<string>()
            .Where(s => NomeValido().IsMatch(s)).Distinct(StringComparer.Ordinal).ToList() ?? [];

    [GeneratedRegex("^[A-Za-z_][A-Za-z0-9_]{0,99}$")]
    private static partial Regex NomeValido();

    [GeneratedRegex("^[a-f0-9]{64}$")]
    private static partial Regex MarcaValida();
}
