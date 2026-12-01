using System.ComponentModel;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using Biason.Agent.Comum.Sessao;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Session;

/// <summary>
/// Um processo lançado pelo host, dentro do seu Job Object (plano, seção 7.4): <c>KILL_ON_JOB_CLOSE</c>, sem
/// permissão de escapar, limite de memória e de processos, tempo máximo. Sobe suspenso, entra no job e só então
/// continua: nenhum filho nasce fora do job. Parar, estourar um limite ou o processo principal terminar encerram a
/// árvore inteira. O handle do job só existe aqui: se o host morrer, o Windows fecha o handle e mata tudo.
/// </summary>
internal sealed partial class Execucao : IDisposable
{
    public const int MemoriaMinimaMb = 16;
    public const int MemoriaMaximaMb = 1024 * 1024;
    public const int ProcessosMaximos = 10_000;
    public const int TempoMaximoS = 7 * 24 * 3600;

    /// <summary>O código de saída que o job encerrado à força deixa nos processos.</summary>
    public const uint CodigoAoEncerrar = 1;

    private const uint GenericWrite = 0x40000000;
    private static readonly TimeSpan EsperaDoFim = TimeSpan.FromSeconds(5);

    private readonly HandleDoKernel _job;
    private readonly SafeProcessHandle _processo;
    private readonly HandleDoKernel _thread;
    private readonly MonitorDeJobs _monitor;
    private readonly nuint _chave;
    private readonly SafeFileHandle? _leituraDaSaida;
    private readonly SafeFileHandle? _leituraDoErro;
    private readonly TimeSpan _tempoMaximo;
    private readonly Lock _trava = new();
    private int _motivo = -1;
    private int _finalizando;
    private bool _descartada;
    private Timer? _relogio;
    private RegisteredWaitHandle? _esperaDoFim;
    private EsperaDoProcesso? _esperaDoProcesso;

    private Execucao(
        string id,
        int pid,
        HandleDoKernel job,
        SafeProcessHandle processo,
        HandleDoKernel thread,
        MonitorDeJobs monitor,
        nuint chave,
        SafeFileHandle? leituraDaSaida,
        SafeFileHandle? leituraDoErro,
        TimeSpan tempoMaximo)
    {
        Id = id;
        Pid = pid;
        _job = job;
        _processo = processo;
        _thread = thread;
        _monitor = monitor;
        _chave = chave;
        _leituraDaSaida = leituraDaSaida;
        _leituraDoErro = leituraDoErro;
        _tempoMaximo = tempoMaximo;
    }

    public string Id { get; }

    public int Pid { get; }

    /// <summary>
    /// Confere o pedido, cria o job e o processo suspenso, já dentro do job. Recusa com <see cref="RecusaDoLancamento"/>.
    /// O processo só anda com <see cref="Iniciar"/>.
    /// </summary>
    public static Execucao Criar(MensagemLancar pedido, PastasPermitidas pastas, MonitorDeJobs monitor)
    {
        ConferirPedido(pedido);
        string pastaTemporaria = Path.Combine(pedido.PastaDeTrabalho, "tmp");
        try
        {
            Directory.CreateDirectory(pastaTemporaria);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            throw new RecusaDoLancamento(CodigosDeFalha.PastaDeTrabalhoInvalida, "não deu para criar a pasta temporária na pasta de trabalho");
        }

        (SafeFileHandle executavel, string caminhoReal) = pastas.Conferir(pedido.Executavel);
        using (executavel)
        {
            char[] ambiente = AmbienteDoProcesso.Bloco(AmbienteDoProcesso.Montar(pastaTemporaria, pedido.Ambiente));
            string linhaDeComando = LinhaDeComando.Montar(caminhoReal, pedido.Argumentos);
            return CriarProcesso(pedido, caminhoReal, linhaDeComando, ambiente, monitor);
        }
    }

    private static void ConferirPedido(MensagemLancar pedido)
    {
        if (!IdValido().IsMatch(pedido.Id))
        {
            throw new RecusaDoLancamento(CodigosDeFalha.PedidoInvalido, "id inválido");
        }

        LimitesDoLancamento limites = pedido.Limites;
        if (limites.MemoriaMb is < MemoriaMinimaMb or > MemoriaMaximaMb
            || limites.Processos is < 1 or > ProcessosMaximos
            || limites.TempoMaximoS is < 1 or > TempoMaximoS)
        {
            throw new RecusaDoLancamento(CodigosDeFalha.LimiteInvalido, "limite de memória, de processos ou de tempo fora da faixa");
        }

        if (!PastasPermitidas.CaminhoBemFormado(pedido.PastaDeTrabalho) || !Directory.Exists(pedido.PastaDeTrabalho))
        {
            throw new RecusaDoLancamento(CodigosDeFalha.PastaDeTrabalhoInvalida, "a pasta de trabalho não existe ou não é um caminho absoluto simples");
        }
    }

    private static unsafe Execucao CriarProcesso(MensagemLancar pedido, string caminhoReal, string linhaDeComando, char[] ambiente, MonitorDeJobs monitor)
    {
        HandleDoKernel? job = null;
        nuint chave = 0;
        SafeFileHandle? entrada = null;
        SafeFileHandle? leituraDaSaida = null;
        SafeFileHandle? escritaDaSaida = null;
        SafeFileHandle? leituraDoErro = null;
        SafeFileHandle? escritaDoErro = null;
        SafeProcessHandle? processo = null;
        HandleDoKernel? thread = null;
        Execucao? execucao = null;
        try
        {
            job = CriarJob(pedido.Limites);
            Execucao? dona = null;
            chave = monitor.Associar(job, mensagem => dona?.Avisar(mensagem));

            entrada = AbrirNul(Nativo.GenericRead);
            if (pedido.CapturarSaida)
            {
                (leituraDaSaida, escritaDaSaida) = CriarCano();
                (leituraDoErro, escritaDoErro) = CriarCano();
            }
            else
            {
                escritaDaSaida = AbrirNul(GenericWrite);
                escritaDoErro = AbrirNul(GenericWrite);
            }

            Nativo.InfoDoProcesso info = Lancar(caminhoReal, linhaDeComando, ambiente, pedido, entrada, escritaDaSaida, escritaDoErro);
            processo = new SafeProcessHandle(info.Processo, ownsHandle: true);
            thread = new HandleDoKernel(info.Thread);

            // A imagem que o Windows carregou é a que foi conferida (nada trocou o arquivo no meio).
            string? imagem = ImagemDoProcesso(processo);
            if (!string.Equals(imagem, caminhoReal, StringComparison.OrdinalIgnoreCase))
            {
                Nativo.TerminateProcess(processo, CodigoAoEncerrar);
                throw new RecusaDoLancamento(CodigosDeFalha.ForaDasPastasPermitidas, "a imagem carregada não é a do executável conferido");
            }

            if (!Nativo.AssignProcessToJobObject(job, processo))
            {
                int erro = Marshal.GetLastPInvokeError();
                Nativo.TerminateProcess(processo, CodigoAoEncerrar);
                throw new RecusaDoLancamento(CodigosDeFalha.FalhaAoCriar, $"não deu para pôr o processo no job ({new Win32Exception(erro).Message})");
            }

            execucao = new Execucao(
                pedido.Id,
                info.Pid,
                job,
                processo,
                thread,
                monitor,
                chave,
                leituraDaSaida,
                leituraDoErro,
                TimeSpan.FromSeconds(pedido.Limites.TempoMaximoS));
            dona = execucao;
            return execucao;
        }
        catch (Win32Exception ex)
        {
            throw new RecusaDoLancamento(CodigosDeFalha.FalhaAoCriar, ex.Message);
        }
        finally
        {
            // As pontas do filho ficam só com ele.
            entrada?.Dispose();
            escritaDaSaida?.Dispose();
            escritaDoErro?.Dispose();
            if (execucao is null)
            {
                if (processo is not null && !processo.IsInvalid)
                {
                    Nativo.TerminateProcess(processo, CodigoAoEncerrar);
                }

                monitor.Desassociar(chave);
                processo?.Dispose();
                thread?.Dispose();
                leituraDaSaida?.Dispose();
                leituraDoErro?.Dispose();
                job?.Dispose();
            }
        }
    }

    private static HandleDoKernel CriarJob(LimitesDoLancamento limites)
    {
        HandleDoKernel job = Nativo.CreateJobObjectW(IntPtr.Zero, null);
        if (job.IsInvalid)
        {
            int erro = Marshal.GetLastPInvokeError();
            job.Dispose();
            throw new Win32Exception(erro, "CreateJobObject");
        }

        // Sem BREAKAWAY_OK nem SILENT_BREAKAWAY_OK: nenhum filho sai do job.
        var info = new Nativo.LimitesEstendidos
        {
            Basicos = new Nativo.LimitesBasicos
            {
                Sinais = Nativo.JobObjectLimitKillOnJobClose
                    | Nativo.JobObjectLimitActiveProcess
                    | Nativo.JobObjectLimitJobMemory
                    | Nativo.JobObjectLimitDieOnUnhandledException,
                ProcessosAtivos = (uint)limites.Processos,
            },
            MemoriaPorJob = (UIntPtr)((ulong)limites.MemoriaMb * 1024 * 1024),
        };
        if (!Nativo.SetInformationJobObject(job, Nativo.JobObjectExtendedLimitInformation, ref info, (uint)Marshal.SizeOf<Nativo.LimitesEstendidos>()))
        {
            int erro = Marshal.GetLastPInvokeError();
            job.Dispose();
            throw new Win32Exception(erro, "SetInformationJobObject(limites)");
        }

        return job;
    }

    private static SafeFileHandle AbrirNul(uint acesso)
    {
        var atributos = new Nativo.AtributosDeSeguranca { Tamanho = Marshal.SizeOf<Nativo.AtributosDeSeguranca>(), Herdavel = 1 };
        SafeFileHandle nul = Nativo.CreateFileW("NUL", acesso, Nativo.FileShareRead | Nativo.FileShareWrite, ref atributos, Nativo.OpenExisting, 0, IntPtr.Zero);
        if (nul.IsInvalid)
        {
            int erro = Marshal.GetLastPInvokeError();
            nul.Dispose();
            throw new Win32Exception(erro, "CreateFile(NUL)");
        }

        return nul;
    }

    /// <summary>Um cano anônimo: a ponta de escrita é herdável (vai para o filho), a de leitura fica só no host.</summary>
    private static (SafeFileHandle Leitura, SafeFileHandle Escrita) CriarCano()
    {
        var atributos = new Nativo.AtributosDeSeguranca { Tamanho = Marshal.SizeOf<Nativo.AtributosDeSeguranca>(), Herdavel = 1 };
        if (!Nativo.CreatePipe(out SafeFileHandle leitura, out SafeFileHandle escrita, ref atributos, 64 * 1024))
        {
            int erro = Marshal.GetLastPInvokeError();
            leitura.Dispose();
            escrita.Dispose();
            throw new Win32Exception(erro, "CreatePipe");
        }

        if (!Nativo.SetHandleInformation(leitura, Nativo.HandleFlagInherit, 0))
        {
            int erro = Marshal.GetLastPInvokeError();
            leitura.Dispose();
            escrita.Dispose();
            throw new Win32Exception(erro, "SetHandleInformation");
        }

        return (leitura, escrita);
    }

    /// <summary>
    /// <c>CreateProcessW</c> suspenso, com ambiente explícito e <c>PROC_THREAD_ATTRIBUTE_HANDLE_LIST</c>: o filho herda
    /// só a entrada (NUL) e as duas saídas, nada mais do host.
    /// </summary>
    private static unsafe Nativo.InfoDoProcesso Lancar(
        string caminhoReal,
        string linhaDeComando,
        char[] ambiente,
        MensagemLancar pedido,
        SafeFileHandle entrada,
        SafeFileHandle saida,
        SafeFileHandle erro)
    {
        SafeFileHandle[] herdados = [entrada, saida, erro];
        bool[] referenciados = new bool[herdados.Length];
        IntPtr lista = IntPtr.Zero;
        IntPtr valores = IntPtr.Zero;
        bool listaPronta = false;
        try
        {
            for (int i = 0; i < herdados.Length; i++)
            {
                herdados[i].DangerousAddRef(ref referenciados[i]);
            }

            nint tamanho = 0;
            Nativo.InitializeProcThreadAttributeList(IntPtr.Zero, 1, 0, ref tamanho);
            lista = Marshal.AllocHGlobal(tamanho);
            if (!Nativo.InitializeProcThreadAttributeList(lista, 1, 0, ref tamanho))
            {
                throw new Win32Exception(Marshal.GetLastPInvokeError(), "InitializeProcThreadAttributeList");
            }

            listaPronta = true;
            valores = Marshal.AllocHGlobal(IntPtr.Size * herdados.Length);
            for (int i = 0; i < herdados.Length; i++)
            {
                Marshal.WriteIntPtr(valores, i * IntPtr.Size, herdados[i].DangerousGetHandle());
            }

            if (!Nativo.UpdateProcThreadAttribute(lista, 0, Nativo.ProcThreadAttributeHandleList, valores, (nuint)(IntPtr.Size * herdados.Length), IntPtr.Zero, IntPtr.Zero))
            {
                throw new Win32Exception(Marshal.GetLastPInvokeError(), "UpdateProcThreadAttribute");
            }

            var partida = new Nativo.InfoDePartidaEstendida
            {
                Basica = new Nativo.InfoDePartida
                {
                    Tamanho = Marshal.SizeOf<Nativo.InfoDePartidaEstendida>(),
                    Sinais = Nativo.StartfUseStdHandles | (pedido.Janela ? 0 : Nativo.StartfUseShowWindow),
                    MostrarJanela = Nativo.SwHide,
                    Entrada = entrada.DangerousGetHandle(),
                    Saida = saida.DangerousGetHandle(),
                    Erro = erro.DangerousGetHandle(),
                },
                ListaDeAtributos = lista,
            };
            uint sinais = Nativo.CreateSuspended | Nativo.CreateUnicodeEnvironment | Nativo.ExtendedStartupInfoPresent | Nativo.CreateDefaultErrorMode;
            if (!pedido.Janela)
            {
                sinais |= Nativo.CreateNoWindow;
            }

            char[] linha = (linhaDeComando + "\0").ToCharArray();
            Nativo.InfoDoProcesso info;
            bool criou;
            fixed (char* ponteiroDaLinha = linha)
            fixed (char* ponteiroDoAmbiente = ambiente)
            {
                criou = Nativo.CreateProcessW(
                    caminhoReal,
                    ponteiroDaLinha,
                    IntPtr.Zero,
                    IntPtr.Zero,
                    herdarHandles: true,
                    sinais,
                    ponteiroDoAmbiente,
                    pedido.PastaDeTrabalho,
                    ref partida,
                    out info);
            }

            if (!criou)
            {
                throw new Win32Exception(Marshal.GetLastPInvokeError(), "CreateProcess");
            }

            return info;
        }
        finally
        {
            if (listaPronta)
            {
                Nativo.DeleteProcThreadAttributeList(lista);
            }

            if (lista != IntPtr.Zero)
            {
                Marshal.FreeHGlobal(lista);
            }

            if (valores != IntPtr.Zero)
            {
                Marshal.FreeHGlobal(valores);
            }

            for (int i = 0; i < herdados.Length; i++)
            {
                if (referenciados[i])
                {
                    herdados[i].DangerousRelease();
                }
            }
        }
    }

    private static unsafe string? ImagemDoProcesso(SafeProcessHandle processo)
    {
        char[] buffer = new char[32768];
        uint tamanho = (uint)buffer.Length;
        fixed (char* inicio = buffer)
        {
            if (!Nativo.QueryFullProcessImageNameW(processo, 0, inicio, ref tamanho))
            {
                return null;
            }
        }

        return new string(buffer, 0, (int)tamanho);
    }

    /// <summary>
    /// Deixa o processo andar e acompanha: saída (se pedida), tempo máximo, avisos do job e o fim. Chame depois de
    /// mandar o <c>lancado</c>, para nenhuma linha de saída chegar antes dele.
    /// </summary>
    public void Iniciar(Func<MensagemSaida, Task> enviarSaida, Func<MensagemTerminou, Task> enviarTerminou, Action<Execucao> aoTerminar)
    {
        var limitador = new LimitadorDeSaida(ProtocoloDaSessao.LinhasDeSaidaPorSegundo);
        var leitores = new List<Task>();
        if (_leituraDaSaida is not null)
        {
            leitores.Add(LeitorDeSaida.Iniciar(Id, FluxoDeSaida.Stdout, _leituraDaSaida, limitador, enviarSaida));
        }

        if (_leituraDoErro is not null)
        {
            leitores.Add(LeitorDeSaida.Iniciar(Id, FluxoDeSaida.Stderr, _leituraDoErro, limitador, enviarSaida));
        }

        lock (_trava)
        {
            if (_descartada)
            {
                return;
            }

            _relogio = new Timer(_ => Encerrar(MotivoDoTermino.Tempo), null, _tempoMaximo, Timeout.InfiniteTimeSpan);
            _esperaDoProcesso = new EsperaDoProcesso(_processo);
            _esperaDoFim = ThreadPool.RegisterWaitForSingleObject(
                _esperaDoProcesso,
                (_, _) => _ = FinalizarAsync(leitores, enviarTerminou, aoTerminar),
                null,
                Timeout.Infinite,
                executeOnlyOnce: true);
        }

        if (Nativo.ResumeThread(_thread) == uint.MaxValue)
        {
            Encerrar(MotivoDoTermino.Parado);
        }

        _thread.Dispose();
    }

    /// <summary>Encerra a árvore inteira. O primeiro motivo é o que vale.</summary>
    public void Encerrar(MotivoDoTermino motivo)
    {
        Interlocked.CompareExchange(ref _motivo, (int)motivo, -1);
        TerminarJob();
    }

    private void Avisar(uint mensagem)
    {
        if (mensagem == Nativo.JobObjectMsgJobMemoryLimit)
        {
            Encerrar(MotivoDoTermino.Memoria);
        }
        else if (mensagem == Nativo.JobObjectMsgActiveProcessLimit)
        {
            Encerrar(MotivoDoTermino.Processos);
        }
    }

    private void TerminarJob()
    {
        try
        {
            Nativo.TerminateJobObject(_job, CodigoAoEncerrar);
        }
        catch (ObjectDisposedException)
        {
        }
    }

    private async Task FinalizarAsync(List<Task> leitores, Func<MensagemTerminou, Task> enviarTerminou, Action<Execucao> aoTerminar)
    {
        if (Interlocked.Exchange(ref _finalizando, 1) != 0)
        {
            return;
        }

        try
        {
            // O principal acabou: o que sobrou da árvore sai junto.
            Interlocked.CompareExchange(ref _motivo, (int)MotivoDoTermino.Normal, -1);
            TerminarJob();
            await EsperarJobVazioAsync().ConfigureAwait(false);
            await Task.WhenAny(Task.WhenAll(leitores), Task.Delay(EsperaDoFim)).ConfigureAwait(false);

            int? codigo = null;
            lock (_trava)
            {
                if (!_descartada && Nativo.GetExitCodeProcess(_processo, out uint saida) && saida != Nativo.StillActive)
                {
                    codigo = unchecked((int)saida);
                }
            }

            var motivo = (MotivoDoTermino)Volatile.Read(ref _motivo);
            await enviarTerminou(new MensagemTerminou { Id = Id, CodigoDeSaida = codigo, Motivo = motivo }).ConfigureAwait(false);
        }
#pragma warning disable CA1031 // A conexão caiu no meio: quem cuida disso é o host (mata tudo e reconecta).
        catch (Exception)
#pragma warning restore CA1031
        {
        }
        finally
        {
            aoTerminar(this);
        }
    }

    private async Task EsperarJobVazioAsync()
    {
        var relogio = Stopwatch.StartNew();
        while (relogio.Elapsed < EsperaDoFim)
        {
            uint ativos;
            lock (_trava)
            {
                if (_descartada
                    || !Nativo.QueryInformationJobObject(_job, Nativo.JobObjectBasicAccountingInformation, out Nativo.ContabilidadeDoJob conta, (uint)Marshal.SizeOf<Nativo.ContabilidadeDoJob>(), IntPtr.Zero))
                {
                    return;
                }

                ativos = conta.ProcessosAtivos;
            }

            if (ativos == 0)
            {
                return;
            }

            await Task.Delay(25).ConfigureAwait(false);
        }
    }

    /// <summary>Fecha o job (o Windows mata o que ainda estiver nele) e solta tudo. Não manda mensagem nenhuma.</summary>
    public void Dispose()
    {
        lock (_trava)
        {
            if (_descartada)
            {
                return;
            }

            _descartada = true;
        }

        _esperaDoFim?.Unregister(null);
        _relogio?.Dispose();
        _monitor.Desassociar(_chave);
        _job.Dispose();
        _esperaDoProcesso?.Dispose();
        _processo.Dispose();
        _thread.Dispose();
    }

    [GeneratedRegex("^[A-Za-z0-9_.-]{1,128}$")]
    private static partial Regex IdValido();

    /// <summary>Espera o handle do processo sem tomar posse dele.</summary>
    private sealed class EsperaDoProcesso : WaitHandle
    {
        public EsperaDoProcesso(SafeProcessHandle processo)
        {
            SafeWaitHandle = new SafeWaitHandle(processo.DangerousGetHandle(), ownsHandle: false);
        }
    }
}

/// <summary>No máximo N linhas por segundo por execução (somando stdout e stderr); o excesso some com um aviso.</summary>
internal sealed class LimitadorDeSaida
{
    private readonly int _porSegundo;
    private readonly Lock _trava = new();
    private long _inicioDaJanela = Stopwatch.GetTimestamp();
    private int _naJanela;
    private bool _avisou;

    public LimitadorDeSaida(int porSegundo)
    {
        _porSegundo = porSegundo;
    }

    public (bool Enviar, bool Avisar) Pedir()
    {
        lock (_trava)
        {
            if (Stopwatch.GetElapsedTime(_inicioDaJanela) >= TimeSpan.FromSeconds(1))
            {
                _inicioDaJanela = Stopwatch.GetTimestamp();
                _naJanela = 0;
                _avisou = false;
            }

            if (_naJanela < _porSegundo)
            {
                _naJanela++;
                return (true, false);
            }

            if (!_avisou)
            {
                _avisou = true;
                return (false, true);
            }

            return (false, false);
        }
    }
}

/// <summary>Lê uma saída do processo, linha a linha, cortando cada linha em 8 KB.</summary>
internal static class LeitorDeSaida
{
    public const string AvisoDeDescarte = "[Portal Biason] saída acima do limite de linhas por segundo; linhas descartadas";
    public const string MarcaDeCorte = " [linha cortada]";

    public static Task Iniciar(string id, FluxoDeSaida fluxo, SafeFileHandle leitura, LimitadorDeSaida limitador, Func<MensagemSaida, Task> enviar)
    {
        return Task.Factory.StartNew(
            () => Ler(id, fluxo, leitura, limitador, enviar),
            CancellationToken.None,
            TaskCreationOptions.LongRunning,
            TaskScheduler.Default);
    }

    private static void Ler(string id, FluxoDeSaida fluxo, SafeFileHandle leitura, LimitadorDeSaida limitador, Func<MensagemSaida, Task> enviar)
    {
        byte[] bloco = new byte[4096];
        byte[] linha = new byte[ProtocoloDaSessao.TamanhoMaximoDaLinhaDeSaida];
        int tamanho = 0;
        bool cortada = false;
        using var fluxoDeLeitura = new FileStream(leitura, FileAccess.Read, 1, isAsync: false);
        try
        {
            while (true)
            {
                int lidos = fluxoDeLeitura.Read(bloco, 0, bloco.Length);
                if (lidos == 0)
                {
                    break;
                }

                for (int i = 0; i < lidos; i++)
                {
                    byte b = bloco[i];
                    if (b == (byte)'\n')
                    {
                        Emitir(id, fluxo, linha, tamanho, cortada, limitador, enviar);
                        tamanho = 0;
                        cortada = false;
                    }
                    else if (tamanho < linha.Length)
                    {
                        linha[tamanho++] = b;
                    }
                    else
                    {
                        cortada = true;
                    }
                }
            }

            if (tamanho > 0 || cortada)
            {
                Emitir(id, fluxo, linha, tamanho, cortada, limitador, enviar);
            }
        }
        catch (IOException)
        {
            // O cano quebrou: a árvore acabou.
        }
    }

    private static void Emitir(string id, FluxoDeSaida fluxo, byte[] linha, int tamanho, bool cortada, LimitadorDeSaida limitador, Func<MensagemSaida, Task> enviar)
    {
        (bool enviarLinha, bool avisar) = limitador.Pedir();
        if (!enviarLinha && !avisar)
        {
            return;
        }

        string texto;
        if (avisar)
        {
            texto = AvisoDeDescarte;
        }
        else
        {
            if (tamanho > 0 && linha[tamanho - 1] == (byte)'\r')
            {
                tamanho--;
            }

            texto = Encoding.UTF8.GetString(linha, 0, tamanho) + (cortada ? MarcaDeCorte : "");
        }

        try
        {
            enviar(new MensagemSaida { Id = id, Fluxo = fluxo, Linha = texto }).GetAwaiter().GetResult();
        }
#pragma warning disable CA1031 // Sem conexão, a saída continua sendo lida (o filho não pode travar) e é descartada.
        catch (Exception)
#pragma warning restore CA1031
        {
        }
    }
}
