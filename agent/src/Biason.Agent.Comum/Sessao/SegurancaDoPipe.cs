using System.ComponentModel;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using System.Text;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Comum.Sessao;

/// <summary>O SID que o Windows dá a um serviço com SID próprio (<c>NT SERVICE\&lt;nome&gt;</c>).</summary>
public static class SidDoServico
{
    /// <summary>O SID do serviço <c>PortalBiason</c> (o mesmo do <c>SidDoServico</c> do MSI).</summary>
    public static SecurityIdentifier PortalBiason { get; } = Calcular("PortalBiason");

    /// <summary>S-1-5-80- seguido do SHA-1 do nome em maiúsculas (UTF-16), em cinco partes de 32 bits.</summary>
    public static SecurityIdentifier Calcular(string nomeDoServico)
    {
        ArgumentException.ThrowIfNullOrWhiteSpace(nomeDoServico);
#pragma warning disable CA5350 // É como o Windows deriva o SID do serviço; não é uso criptográfico.
        byte[] resumo = SHA1.HashData(Encoding.Unicode.GetBytes(nomeDoServico.ToUpperInvariant()));
#pragma warning restore CA5350
        var texto = new StringBuilder("S-1-5-80");
        for (int parte = 0; parte < 5; parte++)
        {
            uint valor = BitConverter.ToUInt32(resumo, parte * 4);
            texto.Append('-').Append(valor.ToString(System.Globalization.CultureInfo.InvariantCulture));
        }

        return new SecurityIdentifier(texto.ToString());
    }
}

/// <summary>
/// A ACL do pipe da sessão: controle total só para o servidor (que também é o dono), leitura e escrita para as contas
/// permitidas, nada para Todos ou Usuários Autenticados, e acesso negado a quem vem pela rede.
/// </summary>
/// <remarks>
/// Em produção o servidor é o SID do serviço (<c>NT SERVICE\PortalBiason</c>), não LocalService: assim nenhum outro
/// serviço LocalService consegue abrir instâncias do pipe nem mudar a ACL.
/// </remarks>
internal static class SegurancaDoPipe
{
    private static readonly SecurityIdentifier Rede = new(WellKnownSidType.NetworkSid, null);

    public static PipeSecurity Montar(SecurityIdentifier servidor, IEnumerable<SecurityIdentifier> clientes)
    {
        return Montar(servidor, servidor, clientes);
    }

    /// <summary>Com o dono separado de quem tem controle total: só os testes usam assim.</summary>
    internal static PipeSecurity Montar(SecurityIdentifier dono, SecurityIdentifier controleTotal, IEnumerable<SecurityIdentifier> clientes)
    {
        var seguranca = new PipeSecurity();
        seguranca.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
        seguranca.SetOwner(dono);
        seguranca.AddAccessRule(new PipeAccessRule(Rede, PipeAccessRights.FullControl, AccessControlType.Deny));
        seguranca.AddAccessRule(new PipeAccessRule(controleTotal, PipeAccessRights.FullControl, AccessControlType.Allow));
        foreach (SecurityIdentifier cliente in clientes)
        {
            if (cliente == controleTotal)
            {
                continue;
            }

            // ReadWrite não inclui CreateNewInstance: o cliente não consegue abrir outra instância com o mesmo nome.
            seguranca.AddAccessRule(new PipeAccessRule(cliente, PipeAccessRights.ReadWrite, AccessControlType.Allow));
        }

        return seguranca;
    }

    /// <summary>
    /// Cria uma instância do pipe com <c>PIPE_REJECT_REMOTE_CLIENTS</c> e, na primeira, <c>FILE_FLAG_FIRST_PIPE_INSTANCE</c>
    /// (se alguém já tiver criado um pipe com esse nome, falha em vez de dividir o nome).
    /// </summary>
    public static NamedPipeServerStream CriarInstancia(string nome, PipeSecurity seguranca, bool primeira, int maximoDeInstancias)
    {
        byte[] descritor = seguranca.GetSecurityDescriptorBinaryForm();
        GCHandle fixado = GCHandle.Alloc(descritor, GCHandleType.Pinned);
        try
        {
            var atributos = new AtributosDeSeguranca
            {
                Tamanho = Marshal.SizeOf<AtributosDeSeguranca>(),
                Descritor = fixado.AddrOfPinnedObject(),
                Herdavel = 0,
            };
            uint modoDeAbertura = PipeAccessDuplex | FileFlagOverlapped | (primeira ? FileFlagFirstPipeInstance : 0);
            uint modoDoPipe = PipeTypeByte | PipeReadModeByte | PipeWait | PipeRejectRemoteClients;
            SafePipeHandle handle = CreateNamedPipeW(
                @"\\.\pipe\" + nome,
                modoDeAbertura,
                modoDoPipe,
                (uint)maximoDeInstancias,
                64 * 1024,
                64 * 1024,
                0,
                ref atributos);
            if (handle.IsInvalid)
            {
                int erro = Marshal.GetLastPInvokeError();
                handle.Dispose();
                throw new IOException($"não deu para criar o pipe {nome}", new Win32Exception(erro));
            }

            try
            {
                return new NamedPipeServerStream(PipeDirection.InOut, isAsync: true, isConnected: false, handle);
            }
            catch
            {
                handle.Dispose();
                throw;
            }
        }
        finally
        {
            fixado.Free();
        }
    }

    public static int PidDoCliente(NamedPipeServerStream pipe)
    {
        if (!GetNamedPipeClientProcessId(pipe.SafePipeHandle, out uint pid))
        {
            throw new Win32Exception(Marshal.GetLastPInvokeError(), "GetNamedPipeClientProcessId");
        }

        return (int)pid;
    }

    /// <summary>O SID e a sessão do Windows de quem está do outro lado, pelo token do cliente (nível identificação).</summary>
    public static (SecurityIdentifier Usuario, int Sessao) IdentificarCliente(NamedPipeServerStream pipe)
    {
        SecurityIdentifier? usuario = null;
        int sessao = -1;
        pipe.RunAsClient(() =>
        {
            using WindowsIdentity cliente = WindowsIdentity.GetCurrent(TokenAccessLevels.Query);
            if (cliente.ImpersonationLevel == TokenImpersonationLevel.Anonymous)
            {
                return;
            }

            usuario = cliente.User;
            if (!GetTokenInformation(cliente.AccessToken, TokenSessionId, out uint valor, sizeof(uint), out _))
            {
                throw new Win32Exception(Marshal.GetLastPInvokeError(), "GetTokenInformation");
            }

            sessao = (int)valor;
        });
        if (usuario is null || sessao < 0)
        {
            throw new UnauthorizedAccessException("cliente sem identidade");
        }

        return (usuario, sessao);
    }

    private const uint PipeAccessDuplex = 0x00000003;
    private const uint FileFlagOverlapped = 0x40000000;
    private const uint FileFlagFirstPipeInstance = 0x00080000;
    private const uint PipeTypeByte = 0x00000000;
    private const uint PipeReadModeByte = 0x00000000;
    private const uint PipeWait = 0x00000000;
    private const uint PipeRejectRemoteClients = 0x00000008;
    private const int TokenSessionId = 12;

    [StructLayout(LayoutKind.Sequential)]
    private struct AtributosDeSeguranca
    {
        public int Tamanho;
        public IntPtr Descritor;
        public int Herdavel;
    }

    [DllImport("kernel32.dll", SetLastError = true, CharSet = CharSet.Unicode, ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    private static extern SafePipeHandle CreateNamedPipeW(
        string nome,
        uint modoDeAbertura,
        uint modoDoPipe,
        uint maximoDeInstancias,
        uint bufferDeSaida,
        uint bufferDeEntrada,
        uint esperaPadrao,
        ref AtributosDeSeguranca atributos);

    [DllImport("kernel32.dll", SetLastError = true, ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe, out uint pid);

    [DllImport("advapi32.dll", SetLastError = true, ExactSpelling = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static extern bool GetTokenInformation(SafeAccessTokenHandle token, int classe, out uint valor, int tamanho, out int devolvido);
}
