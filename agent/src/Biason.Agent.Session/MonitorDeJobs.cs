using System.Collections.Concurrent;
using System.ComponentModel;
using System.Runtime.InteropServices;

namespace Biason.Agent.Session;

/// <summary>
/// Uma porta de conclusão para os avisos de todos os jobs do host (limite de memória, de processos, job vazio). Uma
/// thread lê a porta e entrega cada aviso à execução dona da chave.
/// </summary>
internal sealed class MonitorDeJobs : IDisposable
{
    private static readonly UIntPtr ChaveDeParada = UIntPtr.Zero;

    private readonly HandleDoKernel _porta;
    private readonly ConcurrentDictionary<nuint, Action<uint>> _donos = new();
    private readonly Thread _thread;
    private long _proximaChave;
    private int _descartado;

    public MonitorDeJobs()
    {
        _porta = Nativo.CreateIoCompletionPort(new IntPtr(-1), IntPtr.Zero, UIntPtr.Zero, 1);
        if (_porta.IsInvalid)
        {
            int erro = Marshal.GetLastPInvokeError();
            _porta.Dispose();
            throw new Win32Exception(erro, "CreateIoCompletionPort");
        }

        _thread = new Thread(Ler) { IsBackground = true, Name = "avisos dos jobs" };
        _thread.Start();
    }

    /// <summary>Liga o job à porta; os avisos dele chamam <paramref name="aoAvisar"/> com o código da mensagem.</summary>
    public nuint Associar(HandleDoKernel job, Action<uint> aoAvisar)
    {
        nuint chave = (nuint)Interlocked.Increment(ref _proximaChave);
        _donos[chave] = aoAvisar;
        var porta = new Nativo.PortaDoJob { Chave = (IntPtr)chave, Porta = _porta.DangerousGetHandle() };
        if (!Nativo.SetInformationJobObject(job, Nativo.JobObjectAssociateCompletionPortInformation, ref porta, (uint)Marshal.SizeOf<Nativo.PortaDoJob>()))
        {
            int erro = Marshal.GetLastPInvokeError();
            _donos.TryRemove(chave, out _);
            throw new Win32Exception(erro, "SetInformationJobObject(porta)");
        }

        return chave;
    }

    public void Desassociar(nuint chave) => _donos.TryRemove(chave, out _);

    private void Ler()
    {
        while (true)
        {
            bool leu = Nativo.GetQueuedCompletionStatus(_porta, out uint mensagem, out UIntPtr chave, out IntPtr _, Nativo.Infinito);
            if (!leu)
            {
                if (Volatile.Read(ref _descartado) != 0)
                {
                    return;
                }

                continue;
            }

            if (chave == ChaveDeParada)
            {
                return;
            }

            if (_donos.TryGetValue((nuint)chave, out Action<uint>? dono))
            {
                dono(mensagem);
            }
        }
    }

    public void Dispose()
    {
        if (Interlocked.Exchange(ref _descartado, 1) != 0)
        {
            return;
        }

        Nativo.PostQueuedCompletionStatus(_porta, 0, ChaveDeParada, IntPtr.Zero);
        _thread.Join(TimeSpan.FromSeconds(5));
        _porta.Dispose();
    }
}
