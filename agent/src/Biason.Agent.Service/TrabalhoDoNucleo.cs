using System.ComponentModel;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Service;

/// <summary>
/// Um Job Object com <c>KILL_ON_JOB_CLOSE</c>: o núcleo entra nele e, se o vigia morrer (o Windows fecha o handle), o
/// núcleo morre junto. Assim nunca sobram dois núcleos com a mesma identidade.
/// </summary>
internal sealed partial class TrabalhoDoNucleo : IDisposable
{
    private const int JobObjectExtendedLimitInformation = 9;
    private const uint MatarAoFecharOJob = 0x2000;

    private readonly SafeFileHandle _job;

    public TrabalhoDoNucleo()
    {
        _job = CreateJobObjectW(IntPtr.Zero, null);
        if (_job.IsInvalid)
        {
            throw new Win32Exception(Marshal.GetLastPInvokeError(), "CreateJobObject");
        }

        var limites = new LimitesEstendidos { Basicos = new LimitesBasicos { Sinais = MatarAoFecharOJob } };
        int tamanho = Marshal.SizeOf<LimitesEstendidos>();
        if (!SetInformationJobObject(_job, JobObjectExtendedLimitInformation, ref limites, (uint)tamanho))
        {
            throw new Win32Exception(Marshal.GetLastPInvokeError(), "SetInformationJobObject");
        }
    }

    public void Incluir(System.Diagnostics.Process processo)
    {
        if (!AssignProcessToJobObject(_job, processo.SafeHandle))
        {
            throw new Win32Exception(Marshal.GetLastPInvokeError(), "AssignProcessToJobObject");
        }
    }

    public void Dispose()
    {
        _job.Dispose();
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct LimitesBasicos
    {
        public long TempoPorProcesso;
        public long TempoPorJob;
        public uint Sinais;
        public UIntPtr MinimoDoConjunto;
        public UIntPtr MaximoDoConjunto;
        public uint ProcessosAtivos;
        public UIntPtr Afinidade;
        public uint Prioridade;
        public uint ClasseDeAgendamento;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ContadoresDeEs
    {
        public ulong Leituras;
        public ulong Escritas;
        public ulong Outras;
        public ulong BytesLidos;
        public ulong BytesEscritos;
        public ulong OutrosBytes;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct LimitesEstendidos
    {
        public LimitesBasicos Basicos;
        public ContadoresDeEs Es;
        public UIntPtr MemoriaPorProcesso;
        public UIntPtr MemoriaPorJob;
        public UIntPtr PicoPorProcesso;
        public UIntPtr PicoPorJob;
    }

    [LibraryImport("kernel32.dll", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static partial SafeFileHandle CreateJobObjectW(IntPtr atributos, string? nome);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool SetInformationJobObject(SafeFileHandle job, int classe, ref LimitesEstendidos info, uint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool AssignProcessToJobObject(SafeFileHandle job, SafeProcessHandle processo);
}
