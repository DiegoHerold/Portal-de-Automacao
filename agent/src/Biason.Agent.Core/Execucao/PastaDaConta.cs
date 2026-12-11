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

    /// <summary>
    /// A pasta de dados persistente de uma automação (Agent 0.5.0): criada uma vez com as mesmas regras e nunca apagada
    /// aqui (o que a automação guarda entre execuções e entre versões fica). Já existindo, só garante que a conta que
    /// executa agora pode escrever nela (a conta pode ter mudado).
    /// </summary>
    public static void Garantir(string raiz, string sidDaConta)
    {
        if (!Directory.Exists(raiz))
        {
            Criar(raiz, sidDaConta);
            return;
        }

        var info = new DirectoryInfo(raiz);
        DirectorySecurity seguranca = info.GetAccessControl();
        var conta = new SecurityIdentifier(sidDaConta);
        bool podeEscrever = seguranca.GetAccessRules(includeExplicit: true, includeInherited: false, typeof(SecurityIdentifier))
            .OfType<FileSystemAccessRule>()
            .Any(regra => regra.IdentityReference == conta && regra.AccessControlType == AccessControlType.Allow
                          && (regra.FileSystemRights & FileSystemRights.Modify) == FileSystemRights.Modify);
        if (!podeEscrever)
        {
            seguranca.AddAccessRule(new FileSystemAccessRule(conta, FileSystemRights.Modify,
                InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));
            info.SetAccessControl(seguranca);
        }
    }
}
