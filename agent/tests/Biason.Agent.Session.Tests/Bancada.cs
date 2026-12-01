using System.Collections.Concurrent;
using System.Diagnostics;
using System.Security.Principal;
using System.Text;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session.Tests;

/// <summary>
/// Um núcleo (o servidor do pipe) e um host de sessão de verdade, no mesmo processo, num pipe de nome único. A conta
/// permitida e o servidor esperado são o usuário atual; as pastas permitidas são uma pasta temporária e o PowerShell.
/// </summary>
internal sealed class Bancada : IAsyncDisposable
{
    public static readonly string PowerShell = Path.Combine(Environment.SystemDirectory, @"WindowsPowerShell\v1.0\powershell.exe");

    public static readonly TimeSpan Espera = TimeSpan.FromSeconds(60);

    private readonly CancellationTokenSource _parar = new();
    private Task? _rodando;

    private Bancada(string raiz, string pipe, ServidorDaSessao servidor, HostDaSessao host)
    {
        Raiz = raiz;
        Pipe = pipe;
        Servidor = servidor;
        Host = host;
    }

    public static SecurityIdentifier Eu { get; } = WindowsIdentity.GetCurrent().User!;

    /// <summary>LocalService: um SID que não é o do usuário atual.</summary>
    public static SecurityIdentifier Outro { get; } = new(WellKnownSidType.LocalServiceSid, null);

    public string Raiz { get; }

    public string Pipe { get; }

    public ServidorDaSessao Servidor { get; }

    public HostDaSessao Host { get; }

    public static async Task<Bancada> CriarAsync(
        IReadOnlyList<SecurityIdentifier>? clientesPermitidos = null,
        IReadOnlyList<SecurityIdentifier>? servidoresEsperados = null,
        bool conectarHost = true)
    {
        string raiz = Path.Combine(Path.GetTempPath(), "PortalBiasonSessaoTestes", Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(raiz);
        string pipe = $"PortalBiason.Sessao.Teste.{Guid.NewGuid():N}";
        var servidor = new ServidorDaSessao(new OpcoesDoServidorDaSessao
        {
            NomeDoPipe = pipe,
            ClientesPermitidos = clientesPermitidos ?? [Eu],
            IntervaloDoVivo = TimeSpan.FromSeconds(1),
            SilencioMaximo = TimeSpan.FromSeconds(10),
        });
        await servidor.IniciarAsync();
        var host = new HostDaSessao(new ConfiguracaoDoHost
        {
            NomeDoPipe = pipe,
            ServidoresEsperados = servidoresEsperados ?? [Eu],
            PastasPermitidas = [raiz, PowerShell],
            PastaDosLogs = Path.Combine(raiz, "logs"),
            IntervaloDoVivo = TimeSpan.FromSeconds(1),
            SilencioMaximo = TimeSpan.FromSeconds(10),
            EsperaMinima = TimeSpan.FromMilliseconds(100),
            EsperaMaxima = TimeSpan.FromMilliseconds(500),
        });
        var bancada = new Bancada(raiz, pipe, servidor, host);
        if (conectarHost)
        {
            bancada._rodando = Task.Run(() => host.RodarAsync(bancada._parar.Token));
            using var espera = new CancellationTokenSource(Espera);
            await servidor.EsperarHostAsync(null, espera.Token);
        }

        return bancada;
    }

    public string PastaDeTrabalho(string id)
    {
        string pasta = Path.Combine(Raiz, "trabalho", id);
        Directory.CreateDirectory(pasta);
        return pasta;
    }

    public static string Codificar(string script) => Convert.ToBase64String(Encoding.Unicode.GetBytes(script));

    public PedidoDeLancamento PowerShellCom(
        string id,
        string script,
        LimitesDoLancamento? limites = null,
        ConcurrentQueue<LinhaDeSaida>? saida = null)
    {
        return new PedidoDeLancamento
        {
            Id = id,
            Executavel = PowerShell,
            Argumentos = ["-NoProfile", "-NonInteractive", "-EncodedCommand", Codificar(script)],
            PastaDeTrabalho = PastaDeTrabalho(id),
            Limites = limites ?? new LimitesDoLancamento { MemoriaMb = 1024, Processos = 20, TempoMaximoS = 120 },
            CapturarSaida = saida is not null,
            AoReceberSaida = saida is null ? null : saida.Enqueue,
        };
    }

    public static LimitesDoLancamento Limites(int memoriaMb = 1024, int processos = 20, int tempoMaximoS = 120)
    {
        return new LimitesDoLancamento { MemoriaMb = memoriaMb, Processos = processos, TempoMaximoS = tempoMaximoS };
    }

    /// <summary>Espera um arquivo com um PID aparecer e abre o processo (o handle aberto evita confusão com PID reusado).</summary>
    public static async Task<Process> ProcessoDoArquivoAsync(string arquivo)
    {
        var relogio = Stopwatch.StartNew();
        while (relogio.Elapsed < Espera)
        {
            if (File.Exists(arquivo))
            {
                string texto = "";
                try
                {
                    texto = (await File.ReadAllTextAsync(arquivo)).Trim();
                }
                catch (IOException)
                {
                }

                if (int.TryParse(texto, out int pid))
                {
                    return Process.GetProcessById(pid);
                }
            }

            await Task.Delay(100);
        }

        throw new TimeoutException($"{arquivo} não apareceu");
    }

    /// <summary>PowerShell (principal) que sobe outro PowerShell (filho) que sobe um ping sem fim (neto).</summary>
    public async Task<(Lancamento Lancamento, Process Filho, Process Neto)> LancarArvoreAsync(string id)
    {
        PedidoDeLancamento modelo = PowerShellCom(id, "exit 0");
        string pasta = modelo.PastaDeTrabalho;
        string arquivoDoFilho = Path.Combine(pasta, "filho.txt");
        string arquivoDoNeto = Path.Combine(pasta, "neto.txt");
        string doFilho = $$"""
            $neto = Start-Process -FilePath "$env:SystemRoot\System32\PING.EXE" -ArgumentList '-t','127.0.0.1' -PassThru -WindowStyle Hidden
            Set-Content -Path '{{arquivoDoNeto}}' -Value $neto.Id
            Start-Sleep -Seconds 600
            """;
        string doPrincipal = $$"""
            $filho = Start-Process -FilePath powershell.exe -ArgumentList '-NoProfile','-NonInteractive','-EncodedCommand','{{Codificar(doFilho)}}' -PassThru -WindowStyle Hidden
            Set-Content -Path '{{arquivoDoFilho}}' -Value $filho.Id
            Start-Sleep -Seconds 600
            """;

        Lancamento lancamento = await Servidor.LancarAsync(PowerShellCom(id, doPrincipal), CancellationToken.None);
        Process filho = await ProcessoDoArquivoAsync(arquivoDoFilho);
        Process neto = await ProcessoDoArquivoAsync(arquivoDoNeto);
        Assert.False(filho.HasExited);
        Assert.False(neto.HasExited);
        return (lancamento, filho, neto);
    }

    public async Task PararHostAsync()
    {
        await _parar.CancelAsync();
        await Host.DisposeAsync();
        if (_rodando is not null)
        {
            await _rodando.WaitAsync(Espera);
        }
    }

    public async ValueTask DisposeAsync()
    {
        await PararHostAsync();
        await Servidor.DisposeAsync();
        _parar.Dispose();
        try
        {
            Directory.Delete(Raiz, recursive: true);
        }
        catch (IOException)
        {
        }
        catch (UnauthorizedAccessException)
        {
        }
    }
}
