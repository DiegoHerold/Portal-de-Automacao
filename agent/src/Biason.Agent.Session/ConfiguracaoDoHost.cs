using System.Security.Principal;
using System.Text.Json;
using System.Text.Json.Serialization;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session;

/// <summary>
/// O que o host precisa saber. Vem do <c>PortalBiason.Sessao.json</c> ao lado do executável (em Program Files: só o
/// instalador escreve), se existir, e da linha de comando, que tem a última palavra (os testes usam).
/// </summary>
public sealed record ConfiguracaoDoHost
{
    public const string NomeDoArquivo = "PortalBiason.Sessao.json";

    public string NomeDoPipe { get; init; } = ProtocoloDaSessao.NomeDoPipe;

    /// <summary>Quem pode ser o servidor do pipe. Em produção, o SID do serviço <c>NT SERVICE\PortalBiason</c>.</summary>
    public IReadOnlyList<SecurityIdentifier> ServidoresEsperados { get; init; } = [SidDoServico.PortalBiason];

    /// <summary>Pastas (ou arquivos) de onde o host aceita lançar.</summary>
    public IReadOnlyList<string> PastasPermitidas { get; init; } = PastasPadrao();

    public string PastaDosLogs { get; init; } = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "sessao", "logs");

    public TimeSpan IntervaloDoVivo { get; init; } = ProtocoloDaSessao.IntervaloDoVivo;

    public TimeSpan SilencioMaximo { get; init; } = ProtocoloDaSessao.SilencioMaximo;

    /// <summary>A espera entre tentativas de conectar começa aqui e dobra até <see cref="EsperaMaxima"/>.</summary>
    public TimeSpan EsperaMinima { get; init; } = TimeSpan.FromSeconds(1);

    public TimeSpan EsperaMaxima { get; init; } = TimeSpan.FromSeconds(30);

    /// <summary>
    /// As de produção: as automações e os runtimes do Portal Biason e o PowerShell do Windows. As pastas vêm do Windows
    /// (pastas conhecidas), não de variáveis de ambiente que o usuário possa mudar.
    /// </summary>
    public static IReadOnlyList<string> PastasPadrao()
    {
        string dados = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Portal Biason");
        string system32 = Environment.GetFolderPath(Environment.SpecialFolder.System);
        return
        [
            Path.Combine(dados, "automacoes"),
            Path.Combine(dados, "runtimes"),
            Path.Combine(dados, "ambientes"),
            Path.Combine(system32, @"WindowsPowerShell\v1.0\powershell.exe"),
        ];
    }

    /// <summary>
    /// <c>--config &lt;arquivo&gt;</c> (padrão: ao lado do executável), <c>--pipe &lt;nome&gt;</c>,
    /// <c>--servidor-esperado &lt;SID&gt;</c> e <c>--pasta-permitida &lt;caminho&gt;</c> (repetíveis; trocam a lista),
    /// <c>--logs &lt;pasta&gt;</c>.
    /// </summary>
    public static ConfiguracaoDoHost Ler(string[] args)
    {
        ArgumentNullException.ThrowIfNull(args);
        string arquivo = Valor(args, "--config") ?? Path.Combine(AppContext.BaseDirectory, NomeDoArquivo);
        ConfiguracaoDoHost config = File.Exists(arquivo) ? LerArquivo(arquivo) : new ConfiguracaoDoHost();

        if (Valor(args, "--pipe") is string pipe)
        {
            config = config with { NomeDoPipe = pipe };
        }

        List<string> servidores = Valores(args, "--servidor-esperado");
        if (servidores.Count > 0)
        {
            config = config with { ServidoresEsperados = [.. servidores.Select(s => new SecurityIdentifier(s))] };
        }

        List<string> pastas = Valores(args, "--pasta-permitida");
        if (pastas.Count > 0)
        {
            config = config with { PastasPermitidas = pastas };
        }

        if (Valor(args, "--logs") is string logs)
        {
            config = config with { PastaDosLogs = logs };
        }

        return config;
    }

    private static ConfiguracaoDoHost LerArquivo(string arquivo)
    {
        Arquivo lido = JsonSerializer.Deserialize<Arquivo>(File.ReadAllText(arquivo), OpcoesDoArquivo)
            ?? throw new FormatException($"{arquivo} vazio");
        var config = new ConfiguracaoDoHost();
        if (!string.IsNullOrWhiteSpace(lido.Pipe))
        {
            config = config with { NomeDoPipe = lido.Pipe };
        }

        if (lido.ServidoresEsperados is { Count: > 0 } servidores)
        {
            config = config with { ServidoresEsperados = [.. servidores.Select(s => new SecurityIdentifier(s))] };
        }

        if (lido.PastasPermitidas is { Count: > 0 } pastas)
        {
            config = config with { PastasPermitidas = [.. pastas.Select(ExpandirPastaConhecida)] };
        }

        return config;
    }

    /// <summary>Só <c>%ProgramData%</c>, <c>%SystemRoot%</c> e <c>%windir%</c>, pelas pastas conhecidas do Windows.</summary>
    internal static string ExpandirPastaConhecida(string caminho)
    {
        string dados = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        string windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        return caminho
            .Replace("%ProgramData%", dados, StringComparison.OrdinalIgnoreCase)
            .Replace("%SystemRoot%", windows, StringComparison.OrdinalIgnoreCase)
            .Replace("%windir%", windows, StringComparison.OrdinalIgnoreCase);
    }

    private static string? Valor(string[] args, string nome)
    {
        int indice = Array.IndexOf(args, nome);
        if (indice < 0)
        {
            return null;
        }

        if (indice + 1 >= args.Length)
        {
            throw new ArgumentException($"falta o valor de {nome}");
        }

        return args[indice + 1];
    }

    private static List<string> Valores(string[] args, string nome)
    {
        var valores = new List<string>();
        for (int i = 0; i < args.Length; i++)
        {
            if (args[i] == nome)
            {
                if (i + 1 >= args.Length)
                {
                    throw new ArgumentException($"falta o valor de {nome}");
                }

                valores.Add(args[++i]);
            }
        }

        return valores;
    }

    private static readonly JsonSerializerOptions OpcoesDoArquivo = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        ReadCommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true,
    };

    private sealed record Arquivo
    {
        public string? Pipe { get; init; }

        [JsonPropertyName("servidores_esperados")]
        public List<string>? ServidoresEsperados { get; init; }

        [JsonPropertyName("pastas_permitidas")]
        public List<string>? PastasPermitidas { get; init; }
    }
}
