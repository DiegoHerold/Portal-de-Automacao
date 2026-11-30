using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Text;
using System.Text.Json;

namespace Biason.Agent.Comum;

public enum Nivel
{
    Info,
    Aviso,
    Erro,
}

/// <summary>
/// O registro do Agent (plano, seção 10): uma linha JSON por acontecimento, em arquivos por dia, com tamanho e prazo
/// limitados; e, para o que importa a quem cuida da máquina, o log "Portal Biason" do Windows.
/// </summary>
/// <remarks>
/// Nunca recebe token, segredo nem conteúdo de cliente: quem chama passa só o que pode aparecer num suporte.
/// </remarks>
public sealed class Registro : IDisposable
{
    public const string OrigemNoWindows = "Portal Biason";

    public const long TamanhoMaximoDoArquivo = 10L * 1024 * 1024;
    public const long TamanhoMaximoDaPasta = 100L * 1024 * 1024;
    public static readonly TimeSpan Prazo = TimeSpan.FromDays(14);

    private static readonly JsonSerializerOptions OpcoesDosDados = new() { WriteIndented = false };

    private readonly string _pasta;
    private readonly string _prefixo;
    private readonly TimeProvider _relogio;
    private readonly bool _noConsole;
    private readonly bool _noWindows;
    private readonly Lock _trava = new();
    private FileStream? _arquivo;
    private string? _caminhoAtual;

    public Registro(string pasta, string prefixo, TimeProvider relogio, bool noConsole, bool noWindows)
    {
        _pasta = pasta;
        _prefixo = prefixo;
        _relogio = relogio;
        _noConsole = noConsole;
        _noWindows = noWindows;
        Directory.CreateDirectory(_pasta);
        LimparAntigos();
    }

    public void Info(string evento, string mensagem, object? dados = null) => Escrever(Nivel.Info, evento, mensagem, dados);

    public void Aviso(string evento, string mensagem, object? dados = null) => Escrever(Nivel.Aviso, evento, mensagem, dados);

    public void Erro(string evento, string mensagem, object? dados = null) => Escrever(Nivel.Erro, evento, mensagem, dados);

    /// <summary>Também vai para o log do Windows: só o que quem cuida da máquina precisa ver.</summary>
    public void Importante(Nivel nivel, int idDoEvento, string evento, string mensagem, object? dados = null)
    {
        Escrever(nivel, evento, mensagem, dados);
        if (!_noWindows)
        {
            return;
        }

        EventLogEntryType tipo = nivel switch
        {
            Nivel.Erro => EventLogEntryType.Error,
            Nivel.Aviso => EventLogEntryType.Warning,
            _ => EventLogEntryType.Information,
        };
        try
        {
            // A origem é registrada pelo instalador; sem ela, o Windows tentaria criar (e precisaria de admin).
            EventLog.WriteEntry(OrigemNoWindows, mensagem, tipo, idDoEvento);
        }
        catch (Exception ex) when (ex is InvalidOperationException or System.Security.SecurityException or Win32Exception)
        {
            Escrever(Nivel.Aviso, "registro.windows_falhou", "não deu para escrever no log do Windows", new { erro = ex.GetType().Name });
        }
    }

    private void Escrever(Nivel nivel, string evento, string mensagem, object? dados)
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        string linha = MontarLinha(agora, nivel, evento, mensagem, dados);
        lock (_trava)
        {
            try
            {
                FileStream arquivo = ArquivoDoMomento(agora, linha.Length);
                byte[] bytes = Encoding.UTF8.GetBytes(linha + "\n");
                arquivo.Write(bytes);
                arquivo.Flush();
            }
            catch (IOException)
            {
                // Disco cheio ou arquivo preso: o registro não derruba o Agent.
            }
            catch (UnauthorizedAccessException)
            {
            }

            if (_noConsole)
            {
                Console.Error.WriteLine(linha);
            }
        }
    }

    private static string MontarLinha(DateTimeOffset agora, Nivel nivel, string evento, string mensagem, object? dados)
    {
        using var memoria = new MemoryStream();
        using (var escritor = new Utf8JsonWriter(memoria))
        {
            escritor.WriteStartObject();
            escritor.WriteString("em", Tempo.Formatar(agora));
            escritor.WriteString("nivel", nivel.ToString().ToLowerInvariant());
            escritor.WriteString("evento", evento);
            escritor.WriteString("mensagem", mensagem);
            if (dados is not null)
            {
                escritor.WritePropertyName("dados");
                JsonSerializer.Serialize(escritor, dados, dados.GetType(), OpcoesDosDados);
            }

            escritor.WriteEndObject();
        }

        return Encoding.UTF8.GetString(memoria.ToArray());
    }

    private FileStream ArquivoDoMomento(DateTimeOffset agora, int tamanhoDaLinha)
    {
        string dia = agora.ToString("yyyyMMdd", CultureInfo.InvariantCulture);
        if (_arquivo is not null && _caminhoAtual is not null
            && Path.GetFileName(_caminhoAtual).StartsWith($"{_prefixo}-{dia}", StringComparison.Ordinal)
            && _arquivo.Length + tamanhoDaLinha < TamanhoMaximoDoArquivo)
        {
            return _arquivo;
        }

        _arquivo?.Dispose();
        _arquivo = null;
        LimparAntigos();
        for (int parte = 1; ; parte++)
        {
            string nome = parte == 1 ? $"{_prefixo}-{dia}.jsonl" : $"{_prefixo}-{dia}-{parte}.jsonl";
            string caminho = Path.Combine(_pasta, nome);
            var info = new FileInfo(caminho);
            if (info.Exists && info.Length + tamanhoDaLinha >= TamanhoMaximoDoArquivo)
            {
                continue;
            }

            _arquivo = new FileStream(caminho, FileMode.Append, FileAccess.Write, FileShare.ReadWrite | FileShare.Delete);
            _caminhoAtual = caminho;
            return _arquivo;
        }
    }

    /// <summary>Apaga o que passou do prazo e, se a pasta passar do teto, os mais antigos primeiro.</summary>
    private void LimparAntigos()
    {
        try
        {
            DateTimeOffset limite = _relogio.GetUtcNow() - Prazo;
            List<FileInfo> arquivos = new DirectoryInfo(_pasta)
                .GetFiles($"{_prefixo}-*.jsonl")
                .OrderBy(a => a.LastWriteTimeUtc)
                .ToList();
            long total = arquivos.Sum(a => a.Length);
            foreach (FileInfo arquivo in arquivos)
            {
                if (arquivo.FullName == _caminhoAtual)
                {
                    continue;
                }

                bool vencido = arquivo.LastWriteTimeUtc < limite.UtcDateTime;
                if (vencido || total > TamanhoMaximoDaPasta)
                {
                    total -= arquivo.Length;
                    arquivo.Delete();
                }
            }
        }
        catch (IOException)
        {
        }
        catch (UnauthorizedAccessException)
        {
        }
    }

    public void Dispose()
    {
        lock (_trava)
        {
            _arquivo?.Dispose();
            _arquivo = null;
        }
    }
}
