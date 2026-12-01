using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Session;

/// <summary>Um handle do kernel que se fecha com <c>CloseHandle</c> (job, porta de conclusão, thread).</summary>
internal sealed class HandleDoKernel : SafeHandleZeroOrMinusOneIsInvalid
{
    public HandleDoKernel()
        : base(ownsHandle: true)
    {
    }

    public HandleDoKernel(IntPtr handle)
        : base(ownsHandle: true)
    {
        SetHandle(handle);
    }

    protected override bool ReleaseHandle() => Nativo.CloseHandle(handle);
}

/// <summary>As chamadas ao Windows do host de sessão, todas de System32.</summary>
internal static unsafe partial class Nativo
{
    // Job Object
    public const int JobObjectBasicAccountingInformation = 1;
    public const int JobObjectAssociateCompletionPortInformation = 7;
    public const int JobObjectExtendedLimitInformation = 9;

    public const uint JobObjectLimitActiveProcess = 0x00000008;
    public const uint JobObjectLimitJobMemory = 0x00000200;
    public const uint JobObjectLimitDieOnUnhandledException = 0x00000400;
    public const uint JobObjectLimitKillOnJobClose = 0x00002000;

    public const uint JobObjectMsgActiveProcessLimit = 3;
    public const uint JobObjectMsgActiveProcessZero = 4;
    public const uint JobObjectMsgJobMemoryLimit = 10;

    // Processo
    public const uint CreateSuspended = 0x00000004;
    public const uint CreateUnicodeEnvironment = 0x00000400;
    public const uint ExtendedStartupInfoPresent = 0x00080000;
    public const uint CreateDefaultErrorMode = 0x04000000;
    public const uint CreateNoWindow = 0x08000000;
    public const int StartfUseShowWindow = 0x00000001;
    public const int StartfUseStdHandles = 0x00000100;
    public const short SwHide = 0;
    public const uint ProcThreadAttributeHandleList = 0x00020002;
    public const uint ProcessQueryLimitedInformation = 0x1000;
    public const uint TokenQuery = 0x0008;
    public const uint HandleFlagInherit = 0x00000001;
    public const uint Infinito = 0xFFFFFFFF;
    public const uint StillActive = 259;

    // Arquivos
    public const uint FileReadAttributes = 0x0080;
    public const uint FileShareRead = 0x00000001;
    public const uint FileShareWrite = 0x00000002;
    public const uint OpenExisting = 3;
    public const uint FileFlagBackupSemantics = 0x02000000;
    public const uint GenericRead = 0x80000000;

    [StructLayout(LayoutKind.Sequential)]
    public struct LimitesBasicos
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
    public struct ContadoresDeEs
    {
        public ulong Leituras;
        public ulong Escritas;
        public ulong Outras;
        public ulong BytesLidos;
        public ulong BytesEscritos;
        public ulong OutrosBytes;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct LimitesEstendidos
    {
        public LimitesBasicos Basicos;
        public ContadoresDeEs Es;
        public UIntPtr MemoriaPorProcesso;
        public UIntPtr MemoriaPorJob;
        public UIntPtr PicoPorProcesso;
        public UIntPtr PicoPorJob;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct PortaDoJob
    {
        public IntPtr Chave;
        public IntPtr Porta;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct ContabilidadeDoJob
    {
        public long TempoDeUsuario;
        public long TempoDeKernel;
        public long TempoDeUsuarioNoPeriodo;
        public long TempoDeKernelNoPeriodo;
        public uint FaltasDePagina;
        public uint ProcessosNoTotal;
        public uint ProcessosAtivos;
        public uint ProcessosEncerrados;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct AtributosDeSeguranca
    {
        public int Tamanho;
        public IntPtr Descritor;
        public int Herdavel;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct InfoDePartida
    {
        public int Tamanho;
        public IntPtr Reservado;
        public IntPtr AreaDeTrabalho;
        public IntPtr Titulo;
        public int X;
        public int Y;
        public int Largura;
        public int Altura;
        public int Colunas;
        public int Linhas;
        public int Cores;
        public int Sinais;
        public short MostrarJanela;
        public short Reservado2;
        public IntPtr Reservado3;
        public IntPtr Entrada;
        public IntPtr Saida;
        public IntPtr Erro;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct InfoDePartidaEstendida
    {
        public InfoDePartida Basica;
        public IntPtr ListaDeAtributos;
    }

    [StructLayout(LayoutKind.Sequential)]
    public struct InfoDoProcesso
    {
        public IntPtr Processo;
        public IntPtr Thread;
        public int Pid;
        public int Tid;
    }

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool CloseHandle(IntPtr handle);

    [LibraryImport("kernel32.dll", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial HandleDoKernel CreateJobObjectW(IntPtr atributos, string? nome);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool SetInformationJobObject(HandleDoKernel job, int classe, ref LimitesEstendidos info, uint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool SetInformationJobObject(HandleDoKernel job, int classe, ref PortaDoJob info, uint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool QueryInformationJobObject(HandleDoKernel job, int classe, out ContabilidadeDoJob info, uint tamanho, IntPtr devolvido);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool AssignProcessToJobObject(HandleDoKernel job, SafeProcessHandle processo);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool TerminateJobObject(HandleDoKernel job, uint codigoDeSaida);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool TerminateProcess(SafeProcessHandle processo, uint codigoDeSaida);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial HandleDoKernel CreateIoCompletionPort(IntPtr arquivo, IntPtr portaExistente, UIntPtr chave, uint threads);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool GetQueuedCompletionStatus(HandleDoKernel porta, out uint bytes, out UIntPtr chave, out IntPtr sobreposto, uint espera);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool PostQueuedCompletionStatus(HandleDoKernel porta, uint bytes, UIntPtr chave, IntPtr sobreposto);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool CreatePipe(out SafeFileHandle leitura, out SafeFileHandle escrita, ref AtributosDeSeguranca atributos, uint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool SetHandleInformation(SafeFileHandle handle, uint mascara, uint sinais);

    [LibraryImport("kernel32.dll", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial SafeFileHandle CreateFileW(
        string caminho,
        uint acesso,
        uint compartilhamento,
        ref AtributosDeSeguranca atributos,
        uint criacao,
        uint sinais,
        IntPtr modelo);

    [LibraryImport("kernel32.dll", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial SafeFileHandle CreateFileW(
        string caminho,
        uint acesso,
        uint compartilhamento,
        IntPtr atributos,
        uint criacao,
        uint sinais,
        IntPtr modelo);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial uint GetFinalPathNameByHandleW(SafeFileHandle arquivo, char* buffer, uint tamanho, uint sinais);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool QueryFullProcessImageNameW(SafeProcessHandle processo, uint sinais, char* buffer, ref uint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool InitializeProcThreadAttributeList(IntPtr lista, int quantos, uint sinais, ref nint tamanho);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool UpdateProcThreadAttribute(IntPtr lista, uint sinais, nuint atributo, IntPtr valor, nuint tamanho, IntPtr anterior, IntPtr tamanhoAnterior);

    [LibraryImport("kernel32.dll")]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial void DeleteProcThreadAttributeList(IntPtr lista);

    [LibraryImport("kernel32.dll", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool CreateProcessW(
        string aplicacao,
        char* linhaDeComando,
        IntPtr atributosDoProcesso,
        IntPtr atributosDaThread,
        [MarshalAs(UnmanagedType.Bool)] bool herdarHandles,
        uint sinais,
        char* ambiente,
        string pastaDeTrabalho,
        ref InfoDePartidaEstendida partida,
        out InfoDoProcesso processo);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial uint ResumeThread(HandleDoKernel thread);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool GetExitCodeProcess(SafeProcessHandle processo, out uint codigo);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    public static partial SafeProcessHandle OpenProcess(uint acesso, [MarshalAs(UnmanagedType.Bool)] bool herdar, uint pid);

    [LibraryImport("advapi32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool OpenProcessToken(SafeProcessHandle processo, uint acesso, out SafeAccessTokenHandle token);

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    public static partial bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint pid);
}
