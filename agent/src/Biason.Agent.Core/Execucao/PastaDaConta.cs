using System.Security.AccessControl;
using System.Security.Principal;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// Uma pasta onde a conta que executa escreve (a de cada execução e a dos testes de prontidão, Fase 4): sem herança, só o
/// serviço (pelo SID dele, não LocalService, que outros serviços também são) e a conta que executa (S5, S6).
/// </summary>
internal static class PastaDaConta
{
    /// <summary>Cria <paramref name="raiz"/> do zero (o que havia nela sai).</summary>
    public static void Criar(string raiz, string sidDaConta)
    {
        if (Directory.Exists(raiz))
        {
            PacotesDeAutomacao.ApagarPasta(raiz);
        }

        var seguranca = new DirectorySecurity();
        seguranca.SetAccessRuleProtection(isProtected: true, preserveInheritance: false);
        using (WindowsIdentity eu = WindowsIdentity.GetCurrent())
        {
            seguranca.AddAccessRule(new FileSystemAccessRule(LancadorPeloHost.DonoDosPipes() ?? eu.User!, FileSystemRights.FullControl,
                InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));
        }

        seguranca.AddAccessRule(new FileSystemAccessRule(new SecurityIdentifier(sidDaConta), FileSystemRights.Modify,
            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));
        Directory.CreateDirectory(Path.GetDirectoryName(raiz)!);
        new DirectoryInfo(raiz).Create(seguranca);
    }
}
