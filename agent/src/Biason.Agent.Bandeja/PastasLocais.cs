using System.Diagnostics;
using System.IO.Compression;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// As pastas locais desta pessoa nesta máquina (Fase 5b): qual pasta do computador é cada automação local do Portal.
/// O caminho só existe aqui (<c>%LOCALAPPDATA%\Portal Biason\pastas.json</c>), por Agent; o Portal guarda só o nome
/// da pasta. A página do Portal nunca escolhe um caminho: ela só usa a seleção que a pessoa fez no seletor do Windows
/// (<see cref="Escolher"/>), por um código de uso único.
/// </summary>
public sealed class PastasLocais
{
    public const string ArquivoDaAutomacao = "automation.yaml";
    public const int LimiteDoManifesto = 256 * 1024;

    private readonly string _arquivo;
    private readonly Dictionary<string, string> _selecoes = new(StringComparer.Ordinal);
    private readonly object _trava = new();

    public PastasLocais(string? arquivo = null)
    {
        _arquivo = arquivo ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "pastas.json");
    }

    /// <summary>O que a pasta escolhida tem: o nome, o texto do <c>automation.yaml</c> e o código da seleção.</summary>
    public sealed record Lida(string Selecao, string Nome, string Manifesto);

    /// <summary>
    /// Lê a pasta (só o <c>automation.yaml</c> da raiz, até 256 KB) e guarda o caminho por um código de uso único, que
    /// <see cref="Lembrar"/> troca pela ligação com a automação do Portal.
    /// </summary>
    public Lida Ler(string pasta)
    {
        string caminho = Path.GetFullPath(pasta);
        string manifesto = LerManifesto(caminho);
        string selecao = Guid.NewGuid().ToString("N");
        lock (_trava)
        {
            _selecoes[selecao] = caminho;
        }

        return new Lida(selecao, new DirectoryInfo(caminho).Name, manifesto);
    }

    /// <summary>O seletor de pastas do Windows (a pessoa escolhe); <c>null</c> se ela cancelou.</summary>
    public Lida? Escolher(IWin32Window? dono)
    {
        using var dialogo = new FolderBrowserDialog
        {
            Description = "Escolha a pasta da automação (com o automation.yaml na raiz)",
            UseDescriptionForTitle = true,
            ShowNewFolderButton = false,
        };
        return dialogo.ShowDialog(dono) == DialogResult.OK ? Ler(dialogo.SelectedPath) : null;
    }

    public static string LerManifesto(string pasta)
    {
        string arquivo = Path.Combine(pasta, ArquivoDaAutomacao);
        var info = new FileInfo(arquivo);
        if (!info.Exists)
        {
            throw new InvalidOperationException($"A pasta não tem {ArquivoDaAutomacao} na raiz.");
        }

        if (info.Length > LimiteDoManifesto)
        {
            throw new InvalidOperationException($"O {ArquivoDaAutomacao} passa de 256 KB.");
        }

        return File.ReadAllText(arquivo, Encoding.UTF8);
    }

    /// <summary>Liga a pasta escolhida à automação local que o Portal criou. O código da seleção vale uma vez.</summary>
    public void Lembrar(string agentId, string selecao, long automationId)
    {
        string caminho;
        lock (_trava)
        {
            if (!_selecoes.Remove(selecao, out caminho!))
            {
                throw new InvalidOperationException("Seleção de pasta desconhecida ou já usada.");
            }
        }

        Gravar(agentId, mapa => mapa[automationId.ToString(System.Globalization.CultureInfo.InvariantCulture)] = caminho);
    }

    public void Esquecer(string agentId, long automationId) =>
        Gravar(agentId, mapa => mapa.Remove(automationId.ToString(System.Globalization.CultureInfo.InvariantCulture)));

    /// <summary>A pasta desta automação nesta máquina, para esta pessoa (<c>null</c> se não está ligada aqui).</summary>
    public string? Caminho(string agentId, long automationId) =>
        Mapa(agentId).GetValueOrDefault(automationId.ToString(System.Globalization.CultureInfo.InvariantCulture));

    /// <summary>Cada automação local ligada aqui: o caminho e se a pasta ainda existe.</summary>
    public JsonArray Listar(string agentId)
    {
        var lista = new JsonArray();
        foreach ((string id, string caminho) in Mapa(agentId))
        {
            lista.Add(new JsonObject
            {
                ["automation_id"] = long.Parse(id, System.Globalization.CultureInfo.InvariantCulture),
                ["caminho"] = caminho,
                ["existe"] = File.Exists(Path.Combine(caminho, ArquivoDaAutomacao)),
            });
        }

        return lista;
    }

    /// <summary>O pacote passa disto (zipado): a pasta tem coisa demais para publicar.</summary>
    public const long LimiteDoPacote = 50L * 1024 * 1024;

    /// <summary>Pastas que nunca vão no pacote: controle de versão, ambientes, caches e configuração de editor.</summary>
    private static readonly HashSet<string> PastasFora = new(StringComparer.OrdinalIgnoreCase)
    {
        ".git", ".hg", ".svn", ".venv", "venv", "env", "__pycache__", "node_modules", ".mypy_cache", ".pytest_cache",
        ".ruff_cache", ".tox", ".idea", ".vscode", "dist", "build",
    };

    /// <summary>
    /// "Publicar esta pasta" (Fase 5b): o ZIP da pasta para o Portal virar uma versão nova, que ainda precisa ser assinada.
    /// Fica fora o que não é código da automação nem pode vazar: <see cref="PastasFora"/>, <c>*.pyc</c> e os <c>.env</c>.
    /// </summary>
    public static (byte[] Zip, int Arquivos) Empacotar(string pasta)
    {
        string raiz = Path.GetFullPath(pasta);
        LerManifesto(raiz); // sem automation.yaml na raiz, não é uma automação
        using var memoria = new MemoryStream();
        int arquivos = 0;
        using (var zip = new System.IO.Compression.ZipArchive(memoria, System.IO.Compression.ZipArchiveMode.Create, leaveOpen: true))
        {
            foreach (string arquivo in ArquivosDaPasta(raiz))
            {
                string nome = Path.GetRelativePath(raiz, arquivo).Replace('\\', '/');
                zip.CreateEntryFromFile(arquivo, nome, System.IO.Compression.CompressionLevel.Optimal);
                arquivos++;
                if (memoria.Length > LimiteDoPacote)
                {
                    throw new InvalidOperationException("A pasta passa de 50 MB zipada: tire o que não é da automação.");
                }
            }
        }

        if (memoria.Length > LimiteDoPacote)
        {
            throw new InvalidOperationException("A pasta passa de 50 MB zipada: tire o que não é da automação.");
        }

        return (memoria.ToArray(), arquivos);
    }

    /// <summary>Um arquivo da pasta como vai no manifesto assinado (Fase 5c): caminho com <c>/</c>, SHA-256 e tamanho.</summary>
    public sealed record ArquivoDaPasta(string Caminho, string Sha256, long Tamanho);

    /// <summary>
    /// O código da pasta, do jeito que vai no manifesto assinado e do jeito que a janela confere antes de rodar (a mesma
    /// regra dos dois lados): sem <see cref="PastasFora"/>, <c>*.pyc</c>, <c>.env</c>, <c>desktop.ini</c> e
    /// <c>Thumbs.db</c>, em ordem de caminho.
    /// </summary>
    public static List<ArquivoDaPasta> ListarArquivos(string pasta)
    {
        string raiz = Path.GetFullPath(pasta);
        var lista = new List<ArquivoDaPasta>();
        foreach (string arquivo in ArquivosDaPasta(raiz))
        {
            using FileStream fluxo = File.OpenRead(arquivo);
            lista.Add(new ArquivoDaPasta(Path.GetRelativePath(raiz, arquivo).Replace('\\', '/'),
                Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(fluxo)), fluxo.Length));
        }

        return [.. lista.OrderBy(a => a.Caminho, StringComparer.Ordinal)];
    }

    private static IEnumerable<string> ArquivosDaPasta(string pasta)
    {
        foreach (string arquivo in Directory.EnumerateFiles(pasta).Order(StringComparer.Ordinal))
        {
            string nome = Path.GetFileName(arquivo);
            bool fora = nome.EndsWith(".pyc", StringComparison.OrdinalIgnoreCase)
                || nome.Equals(".env", StringComparison.OrdinalIgnoreCase)
                || nome.StartsWith(".env.", StringComparison.OrdinalIgnoreCase)
                || nome.Equals("desktop.ini", StringComparison.OrdinalIgnoreCase)
                || nome.Equals("Thumbs.db", StringComparison.OrdinalIgnoreCase);
            if (!fora && !File.GetAttributes(arquivo).HasFlag(FileAttributes.ReparsePoint))
            {
                yield return arquivo;
            }
        }

        foreach (string dentro in Directory.EnumerateDirectories(pasta).Order(StringComparer.Ordinal))
        {
            if (PastasFora.Contains(Path.GetFileName(dentro)) || File.GetAttributes(dentro).HasFlag(FileAttributes.ReparsePoint))
            {
                continue;
            }

            foreach (string arquivo in ArquivosDaPasta(dentro))
            {
                yield return arquivo;
            }
        }
    }

    public void Abrir(string agentId, long automationId)
    {
        if (Caminho(agentId, automationId) is { } caminho && Directory.Exists(caminho))
        {
            using var _ = Process.Start(new ProcessStartInfo("explorer.exe") { ArgumentList = { caminho }, UseShellExecute = false });
        }
    }

    private Dictionary<string, string> Mapa(string agentId)
    {
        try
        {
            if (!File.Exists(_arquivo))
            {
                return [];
            }

            JsonObject? tudo = JsonNode.Parse(File.ReadAllText(_arquivo)) as JsonObject;
            return tudo?[agentId] is JsonObject doAgent
                ? doAgent.Where(p => p.Value is JsonValue).ToDictionary(p => p.Key, p => p.Value!.GetValue<string>(), StringComparer.Ordinal)
                : [];
        }
        catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException or UnauthorizedAccessException)
        {
            return [];
        }
    }

    private void Gravar(string agentId, Action<Dictionary<string, string>> mudar)
    {
        lock (_trava)
        {
            JsonObject tudo;
            try
            {
                tudo = File.Exists(_arquivo) ? JsonNode.Parse(File.ReadAllText(_arquivo)) as JsonObject ?? [] : [];
            }
            catch (JsonException)
            {
                tudo = [];
            }

            Dictionary<string, string> mapa = Mapa(agentId);
            mudar(mapa);
            var doAgent = new JsonObject();
            foreach ((string id, string caminho) in mapa)
            {
                doAgent[id] = caminho;
            }

            tudo[agentId] = doAgent;
            Directory.CreateDirectory(Path.GetDirectoryName(_arquivo)!);
            string temporario = _arquivo + ".tmp";
            File.WriteAllText(temporario, tudo.ToJsonString(new JsonSerializerOptions { WriteIndented = true }));
            File.Move(temporario, _arquivo, overwrite: true);
        }
    }
}
