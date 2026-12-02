using System.Security.Cryptography;
using System.Text;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela fica conectada (ADR-044): o lembrete que o Portal devolve no login da janela fica guardado cifrado pela conta
/// do Windows (DPAPI, só esta conta neste PC abre), um por máquina do Portal, fora da página (que roda em modo privado e
/// não guarda nada). Ao abrir, a página pede o lembrete e troca por uma sessão; "Sair" apaga.
/// </summary>
public static class SessaoLembrada
{
    public static string Pasta { get; set; } = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Portal Biason", "sessoes");

    private static string Arquivo(string agentId)
    {
        if (string.IsNullOrWhiteSpace(agentId) || agentId.Length > 80 || !agentId.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-'))
        {
            throw new ArgumentException("máquina inválida", nameof(agentId));
        }

        return Path.Combine(Pasta, agentId + ".bin");
    }

    private static byte[] Entropia(string agentId) => Encoding.UTF8.GetBytes("PortalBiason.Janela.Sessao:" + agentId);

    public static void Guardar(string agentId, string lembrete)
    {
        if (string.IsNullOrWhiteSpace(lembrete) || lembrete.Length > 200)
        {
            throw new ArgumentException("lembrete inválido", nameof(lembrete));
        }

        Directory.CreateDirectory(Pasta);
        byte[] cifrado = ProtectedData.Protect(Encoding.UTF8.GetBytes(lembrete), Entropia(agentId), DataProtectionScope.CurrentUser);
        string temporario = Arquivo(agentId) + ".novo";
        File.WriteAllBytes(temporario, cifrado);
        File.Move(temporario, Arquivo(agentId), overwrite: true);
    }

    /// <summary>O lembrete guardado, ou <c>null</c> (nenhum, ou de outra conta do Windows: não abre).</summary>
    public static string? Ler(string agentId)
    {
        string arquivo = Arquivo(agentId);
        if (!File.Exists(arquivo))
        {
            return null;
        }

        try
        {
            return Encoding.UTF8.GetString(ProtectedData.Unprotect(File.ReadAllBytes(arquivo), Entropia(agentId), DataProtectionScope.CurrentUser));
        }
        catch (CryptographicException)
        {
            Esquecer(agentId);
            return null;
        }
    }

    public static void Esquecer(string agentId)
    {
        string arquivo = Arquivo(agentId);
        if (File.Exists(arquivo))
        {
            File.Delete(arquivo);
        }
    }
}
