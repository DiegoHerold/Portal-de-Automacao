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
/// Aviso ou erro igual (mesmo nível, evento e mensagem) que se repete dentro de <see cref="JanelaDeRepeticao"/> não
/// ganha uma linha por vez: a primeira é escrita e, quando a janela fecha, sai uma linha só com quantas vezes repetiu,
/// desde quando e os dados da última. O log do Windows segue a mesma regra.
/// Nunca recebe token, segredo nem conteúdo de cliente: quem chama passa só o que pode aparecer num suporte.
/// </remarks>
public sealed class Registro : IDisposable
{
    public const string OrigemNoWindows = "Portal Biason";

    public const long TamanhoMaximoDoArquivo = 10L * 1024 * 1024;
    public const long TamanhoMaximoDaPasta = 100L * 1024 * 1024;
    public static readonly TimeSpan Prazo = TimeSpan.FromDays(14);
    public static readonly TimeSpan JanelaDeRepeticao = TimeSpan.FromSeconds(60);
    private const int MaximoDeRepeticoesAbertas = 256;

    private static readonly JsonSerializerOptions OpcoesDosDados = new() { WriteIndented = false };

    private readonly string _pasta;
    private readonly string _prefixo;
    private readonly TimeProvider _relogio;
    private readonly bool _noConsole;
    private readonly bool _noWindows;
    private readonly Lock _trava = new();
    private FileStream? _arquivo;
    private string? _caminhoAtual;
    private readonly Dictionary<(Nivel Nivel, string Evento, string Mensagem), Repeticao> _repeticoes = [];

    private sealed class Repeticao(DateTimeOffset inicio)
    {
        public DateTimeOffset Inicio { get; } = inicio;
        public int Vezes { get; set; }
        public DateTimeOffset? Desde { get; set; }
        public DateTimeOffset? Ultima { get; set; }
        public object? Dados { get; set; }
    }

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
        if (!Escrever(nivel, evento, mensagem, dados) || !_noWindows)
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

    /// <summary>Escreve a linha; devolve falso quando ela era repetição e ficou só contada.</summary>
    private bool Escrever(Nivel nivel, string evento, string mensagem, object? dados)
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        lock (_trava)
        {
            FecharRepeticoes(agora, todas: false);
            if (nivel != Nivel.Info)
            {
                var chave = (nivel, evento, mensagem);
                if (_repeticoes.TryGetValue(chave, out Repeticao? repeticao))
                {
                    repeticao.Vezes++;
                    repeticao.Desde ??= agora;
                    repeticao.Ultima = agora;
                    repeticao.Dados = dados;
                    return false;
                }

                if (_repeticoes.Count >= MaximoDeRepeticoesAbertas)
                {
                    FecharRepeticoes(agora, todas: true);
                }

                _repeticoes[chave] = new Repeticao(agora);
            }

            GravarLinha(MontarLinha(agora, nivel, evento, mensagem, dados));
            return true;
        }
    }

    // Quem chama já está com a trava.
    private void FecharRepeticoes(DateTimeOffset agora, bool todas)
    {
        if (_repeticoes.Count == 0)
        {
            return;
        }

        foreach (var (chave, repeticao) in _repeticoes.Where(par => todas || agora - par.Value.Inicio >= JanelaDeRepeticao).ToList())
        {
            _repeticoes.Remove(chave);
            if (repeticao.Vezes == 0)
            {
                continue;
            }

            string desde = Tempo.Formatar(repeticao.Desde!.Value);
            string ultima = Tempo.Formatar(repeticao.Ultima!.Value);
            string vezes = repeticao.Vezes == 1 ? "1 repetição" : $"{repeticao.Vezes} repetições";
            GravarLinha(MontarLinha(agora, chave.Nivel, chave.Evento, $"{vezes} desde {desde}; a última às {ultima}: {chave.Mensagem}",
                new RepeticoesAgrupadas(repeticao.Vezes, desde, ultima, repeticao.Dados)));
        }
    }

    private sealed record RepeticoesAgrupadas(
        [property: System.Text.Json.Serialization.JsonPropertyName("repeticoes")] int Repeticoes,
        [property: System.Text.Json.Serialization.JsonPropertyName("desde")] string Desde,
        [property: System.Text.Json.Serialization.JsonPropertyName("ultima")] string Ultima,
        [property: System.Text.Json.Serialization.JsonPropertyName("dados_da_ultima")] object? DadosDaUltima);

    // Quem chama já está com a trava.
    private void GravarLinha(string linha)
    {
        try
        {
            FileStream arquivo = ArquivoDoMomento(_relogio.GetUtcNow(), linha.Length);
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
            FecharRepeticoes(_relogio.GetUtcNow(), todas: true);
            _arquivo?.Dispose();
            _arquivo = null;
        }
    }
}
