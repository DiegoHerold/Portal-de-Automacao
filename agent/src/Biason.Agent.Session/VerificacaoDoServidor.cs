using System.IO.Pipes;
using System.Security.Principal;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Session;

/// <summary>
/// Antes de mandar qualquer coisa, o host confere que do outro lado está o núcleo, e não um processo que pegou o nome
/// do pipe antes dele.
/// </summary>
/// <remarks>
/// <para>1. O <b>dono do pipe</b> tem de ser um dos SIDs esperados. Só quem tem o SID no próprio token consegue criar
/// objeto com esse dono (sem ser admin), e o SID do serviço <c>NT SERVICE\PortalBiason</c> só o processo do serviço
/// tem. O cliente só tem leitura e escrita: não muda o dono.</para>
/// <para>2. Se der para abrir o processo do servidor (<c>GetNamedPipeServerProcessId</c>), o token dele também tem de
/// ter um dos SIDs esperados, como usuário ou grupo ativo. A conta robô em geral não consegue abrir o processo de um
/// serviço; aí vale só a primeira conferência, que basta.</para>
/// </remarks>
internal static class VerificacaoDoServidor
{
    public sealed record Resultado(bool Confiavel, string Motivo, int Pid, string? Dono);

    public static Resultado Conferir(NamedPipeClientStream pipe, IReadOnlyCollection<SecurityIdentifier> esperados)
    {
        int pid = PidDoServidor(pipe.SafePipeHandle);
        SecurityIdentifier? dono;
        try
        {
            PipeSecurity seguranca = pipe.GetAccessControl();
            dono = seguranca.GetOwner(typeof(SecurityIdentifier)) as SecurityIdentifier;
        }
        catch (Exception ex) when (ex is UnauthorizedAccessException or InvalidOperationException or IOException)
        {
            return new Resultado(false, "não deu para ler o dono do pipe", pid, null);
        }

        if (dono is null || !esperados.Contains(dono))
        {
            return new Resultado(false, "o dono do pipe não é o esperado", pid, dono?.Value);
        }

        bool? tokenConfere = TokenDoServidorConfere(pid, esperados);
        if (tokenConfere == false)
        {
            return new Resultado(false, "o processo do servidor não tem o SID esperado", pid, dono.Value);
        }

        return new Resultado(true, tokenConfere == true ? "dono e token conferem" : "dono confere (token não acessível)", pid, dono.Value);
    }

    private static int PidDoServidor(SafePipeHandle pipe)
    {
        return Nativo.GetNamedPipeServerProcessId(pipe, out uint pid) ? (int)pid : 0;
    }

    /// <summary><c>null</c> quando não dá para abrir o processo ou o token (outra conta, como deve ser em produção).</summary>
    private static bool? TokenDoServidorConfere(int pid, IReadOnlyCollection<SecurityIdentifier> esperados)
    {
        if (pid <= 0)
        {
            return null;
        }

        using SafeProcessHandle processo = Nativo.OpenProcess(Nativo.ProcessQueryLimitedInformation, false, (uint)pid);
        if (processo.IsInvalid)
        {
            return null;
        }

        if (!Nativo.OpenProcessToken(processo, Nativo.TokenQuery, out SafeAccessTokenHandle token))
        {
            token.Dispose();
            return null;
        }

        using (token)
        {
            using var identidade = new WindowsIdentity(token.DangerousGetHandle());
            if (identidade.User is SecurityIdentifier usuario && esperados.Contains(usuario))
            {
                return true;
            }

            // Grupos ativos (o WindowsIdentity já deixa de fora os de só negação): o SID do serviço vem como grupo.
            foreach (IdentityReference grupo in identidade.Groups ?? [])
            {
                if (grupo is SecurityIdentifier sid && esperados.Contains(sid))
                {
                    return true;
                }
            }

            return false;
        }
    }

    /// <summary>Só para conferir nos testes e no log: o SID do processo atual.</summary>
    public static SecurityIdentifier UsuarioAtual()
    {
        using WindowsIdentity atual = WindowsIdentity.GetCurrent();
        return atual.User ?? throw new InvalidOperationException("processo sem usuário");
    }
}
