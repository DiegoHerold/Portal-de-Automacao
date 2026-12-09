using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Security;
using System.Security.Principal;
using Microsoft.Win32;

namespace Biason.Agent.Core.Inventario;

/// <summary>
/// A fonte de verdade do inventário: o registro (<c>HKLM</c>, só leitura), as pastas e as versões dos arquivos, os
/// volumes e o estado dos serviços pelo gerenciador de serviços do Windows (<c>EnumServicesStatusExW</c>, que a conta
/// do serviço consegue ler sem administrador). Nada daqui grava, a não ser o arquivo de teste de <see cref="Gravavel"/>.
/// </summary>
public sealed partial class FonteDoWindows : IFonteDoInventario
{
    private const long Mega = 1024 * 1024;

    public bool SistemaDe64Bits => Environment.Is64BitOperatingSystem;

    public string? Arquitetura => RuntimeInformation.OSArchitecture switch
    {
        Architecture.X64 => "x64",
        Architecture.X86 => "x86",
        Architecture.Arm64 => "arm64",
        _ => null,
    };

    public int ProcessadoresLogicos => Environment.ProcessorCount;

    public long? MemoriaTotalMb => Presenca.MemoriaTotalMb();

    public IReadOnlyList<string> Subchaves(VistaDoRegistro vista, string caminho)
    {
        try
        {
            using RegistryKey? chave = Abrir(vista, caminho);
            return chave?.GetSubKeyNames() ?? [];
        }
        catch (Exception ex) when (ex is SecurityException or UnauthorizedAccessException or IOException)
        {
            return [];
        }
    }

    public IReadOnlyDictionary<string, object>? Valores(VistaDoRegistro vista, string caminho)
    {
        try
        {
            using RegistryKey? chave = Abrir(vista, caminho);
            if (chave is null)
            {
                return null;
            }

            var valores = new Dictionary<string, object>(StringComparer.OrdinalIgnoreCase);
            foreach (string nome in chave.GetValueNames())
            {
                if (chave.GetValue(nome) is { } valor)
                {
                    valores[nome] = valor;
                }
            }

            return valores;
        }
        catch (Exception ex) when (ex is SecurityException or UnauthorizedAccessException or IOException)
        {
            return null;
        }
    }

    public IReadOnlyList<VolumeDoDisco> Volumes()
    {
        var volumes = new List<VolumeDoDisco>();
        foreach (DriveInfo disco in DriveInfo.GetDrives())
        {
            try
            {
                if (disco.DriveType == DriveType.Fixed && disco.IsReady)
                {
                    volumes.Add(new VolumeDoDisco(disco.Name.TrimEnd('\\'), disco.DriveFormat, disco.TotalSize / Mega, disco.TotalFreeSpace / Mega));
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
            }
        }

        return volumes;
    }

    public IReadOnlyList<string> PastasDeProgramas() =>
        new[] { Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86) }
            .Where(pasta => pasta.Length > 0)
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .ToList();

    public IReadOnlyList<string> Subpastas(string pasta)
    {
        try
        {
            return Directory.Exists(pasta) ? Directory.GetDirectories(pasta).Select(Path.GetFileName).OfType<string>().ToList() : [];
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return [];
        }
    }

    public bool ArquivoExiste(string caminho) => File.Exists(caminho);

    public string? VersaoDoArquivo(string caminho)
    {
        try
        {
            FileVersionInfo info = FileVersionInfo.GetVersionInfo(caminho);
            if ((info.FileMajorPart | info.FileMinorPart | info.FileBuildPart | info.FilePrivatePart) != 0)
            {
                return $"{info.FileMajorPart}.{info.FileMinorPart}.{info.FileBuildPart}.{info.FilePrivatePart}";
            }

            return string.IsNullOrWhiteSpace(info.FileVersion) ? null : info.FileVersion.Trim();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return null;
        }
    }

    public ContaDoProcesso Conta()
    {
        using WindowsIdentity identidade = WindowsIdentity.GetCurrent();
        return new ContaDoProcesso(identidade.User?.Value ?? "", identidade.Name);
    }

    public bool ContaEAdministradora()
    {
        using WindowsIdentity identidade = WindowsIdentity.GetCurrent();
        return new WindowsPrincipal(identidade).IsInRole(WindowsBuiltInRole.Administrator);
    }

    public long? LivreMb(string pasta)
    {
        try
        {
            string? raiz = Path.GetPathRoot(Path.GetFullPath(pasta));
            return raiz is null ? null : new DriveInfo(raiz).AvailableFreeSpace / Mega;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or ArgumentException)
        {
            return null;
        }
    }

    public bool Gravavel(string pasta)
    {
        try
        {
            Directory.CreateDirectory(pasta);
            using var teste = new FileStream(
                Path.Combine(pasta, $".gravavel-{Guid.NewGuid():N}"), FileMode.CreateNew, FileAccess.Write, FileShare.None, 1, FileOptions.DeleteOnClose);
            teste.WriteByte(1);
            return true;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return false;
        }
    }

    public IReadOnlyDictionary<string, string>? EstadosDosServicos()
    {
        IntPtr gerente = OpenSCManagerW(null, null, GerenteConectar | GerenteListar);
        if (gerente == IntPtr.Zero)
        {
            return null;
        }

        try
        {
            var estados = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            int passo = Marshal.SizeOf<ServicoListado>();
            uint retomada = 0;
            uint tamanho = 64 * 1024;
            for (int volta = 0; volta < 64; volta++)
            {
                IntPtr bloco = Marshal.AllocHGlobal((nint)tamanho);
                try
                {
                    bool terminou = EnumServicesStatusExW(gerente, InformacaoDoProcesso, ServicosWin32, TodosOsEstados, bloco, tamanho, out uint faltam,
                        out uint quantos, ref retomada, null);
                    if (!terminou && Marshal.GetLastPInvokeError() != MaisDados)
                    {
                        return null;
                    }

                    for (int i = 0; i < quantos; i++)
                    {
                        ServicoListado servico = Marshal.PtrToStructure<ServicoListado>(bloco + (i * passo));
                        if (Marshal.PtrToStringUni(servico.Nome) is { Length: > 0 } nome)
                        {
                            estados[nome] = servico.Estado switch
                            {
                                Executando => "executando",
                                Parado => "parado",
                                _ => "outro",
                            };
                        }
                    }

                    if (terminou)
                    {
                        return estados;
                    }

                    if (quantos == 0)
                    {
                        tamanho = Math.Min(Math.Max(faltam, tamanho * 2), 4 * 1024 * 1024);
                    }
                }
                finally
                {
                    Marshal.FreeHGlobal(bloco);
                }
            }

            return estados;
        }
        finally
        {
            CloseServiceHandle(gerente);
        }
    }

    private static RegistryKey? Abrir(VistaDoRegistro vista, string caminho)
    {
        RegistryView visao = vista switch
        {
            VistaDoRegistro.Bits64 => RegistryView.Registry64,
            VistaDoRegistro.Bits32 => RegistryView.Registry32,
            _ => RegistryView.Default,
        };
        using RegistryKey raiz = RegistryKey.OpenBaseKey(RegistryHive.LocalMachine, visao);
        return raiz.OpenSubKey(caminho, writable: false);
    }

    private const uint GerenteConectar = 0x0001;
    private const uint GerenteListar = 0x0004;
    private const int InformacaoDoProcesso = 0; // SC_ENUM_PROCESS_INFO
    private const uint ServicosWin32 = 0x30; // SERVICE_WIN32_OWN_PROCESS | SERVICE_WIN32_SHARE_PROCESS
    private const uint TodosOsEstados = 0x3;
    private const int MaisDados = 234; // ERROR_MORE_DATA
    private const uint Parado = 1;
    private const uint Executando = 4;

    /// <summary><c>ENUM_SERVICE_STATUS_PROCESSW</c>.</summary>
    [StructLayout(LayoutKind.Sequential)]
    private struct ServicoListado
    {
        public IntPtr Nome;
        public IntPtr NomeDeExibicao;
        public uint Tipo;
        public uint Estado;
        public uint ControlesAceitos;
        public uint SaidaWin32;
        public uint SaidaDoServico;
        public uint Marco;
        public uint Espera;
        public uint Processo;
        public uint Sinais;
    }

    [LibraryImport("advapi32.dll", EntryPoint = "OpenSCManagerW", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static partial IntPtr OpenSCManagerW(string? maquina, string? banco, uint acesso);

    [LibraryImport("advapi32.dll", EntryPoint = "EnumServicesStatusExW", SetLastError = true, StringMarshalling = StringMarshalling.Utf16)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool EnumServicesStatusExW(
        IntPtr gerente,
        int nivel,
        uint tipo,
        uint estado,
        IntPtr bloco,
        uint tamanho,
        out uint faltam,
        out uint quantos,
        ref uint retomada,
        string? grupo);

    [LibraryImport("advapi32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool CloseServiceHandle(IntPtr handle);
}
