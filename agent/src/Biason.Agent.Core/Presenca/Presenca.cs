using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;

namespace Biason.Agent.Core;

/// <summary>
/// O que o Agent conta de si: o sinal de vida (<c>agent.heartbeat</c>) e as capacidades
/// (<c>agent.capabilities.updated</c>). Nesta fase os pools ficam zerados: o Portal não oferece trabalho a quem não tem
/// lugar, e a capacidade <c>agent.execution</c> vai como indisponível.
/// </summary>
public static partial class Presenca
{
    private static readonly DateTimeOffset InicioDasRevisoes = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    public static JsonObject SinalDeVida(DateTimeOffset agoraNoPortal, string versao, TimeSpan noAr, string pastaDeDados)
    {
        var pool = () => new JsonObject { ["recommended_total"] = 0, ["used"] = 0, ["reserved"] = 0 };
        return new JsonObject
        {
            ["observed_at"] = Tempo.Formatar(agoraNoPortal),
            ["agent_version"] = versao,
            ["uptime_seconds"] = (long)Math.Max(0, noAr.TotalSeconds),
            ["health"] = "healthy",
            ["resources"] = Recursos(pastaDeDados),
            ["interactive_session"] = new JsonObject { ["available"] = false, ["session_type"] = "none" },
            ["pools"] = new JsonObject { ["interactive"] = pool(), ["browser"] = pool(), ["background"] = pool() },
            ["running_attempts"] = new JsonArray(),
            ["desired_state_revision_applied"] = 0,
        };
    }

    /// <summary>A lista inteira. A revisão cresce com o tempo, então nunca volta atrás quando o núcleo reinicia.</summary>
    public static JsonObject Capacidades(DateTimeOffset agoraNoPortal, string versao, bool noTpm)
    {
        string agora = Tempo.Formatar(agoraNoPortal);
        long revisao = Math.Max(1, (long)(agoraNoPortal - InicioDasRevisoes).TotalSeconds);
        return new JsonObject
        {
            ["revision"] = revisao,
            ["capabilities"] = new JsonArray
            {
                new JsonObject
                {
                    ["key"] = "agent.core",
                    ["status"] = "available",
                    ["version"] = versao,
                    ["observed_at"] = agora,
                },
                new JsonObject
                {
                    ["key"] = "agent.execution",
                    ["status"] = "unavailable",
                    ["attributes"] = new JsonObject { ["motivo"] = "esta versão ainda não executa automações" },
                    ["observed_at"] = agora,
                },
                new JsonObject
                {
                    ["key"] = "agent.identity.tpm",
                    ["status"] = noTpm ? "available" : "unavailable",
                    ["observed_at"] = agora,
                },
            },
        };
    }

    private static JsonObject Recursos(string pastaDeDados)
    {
        var recursos = new JsonObject();
        var memoria = new EstadoDaMemoria { Tamanho = (uint)Marshal.SizeOf<EstadoDaMemoria>() };
        if (GlobalMemoryStatusEx(ref memoria))
        {
            recursos["memory_total_mb"] = (long)(memoria.TotalFisica / (1024 * 1024));
            recursos["memory_available_mb"] = (long)(memoria.FisicaLivre / (1024 * 1024));
            recursos["memory_usage_percentage"] = (double)memoria.CargaDeMemoria;
        }

        try
        {
            string? raiz = Path.GetPathRoot(Path.GetFullPath(pastaDeDados));
            if (raiz is not null)
            {
                var disco = new DriveInfo(raiz);
                recursos["disk_free_mb"] = disco.AvailableFreeSpace / (1024 * 1024);
                recursos["disk_usage_percentage"] = Math.Round(100.0 * (disco.TotalSize - disco.TotalFreeSpace) / disco.TotalSize, 1);
            }
        }
        catch (IOException)
        {
        }

        return recursos;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct EstadoDaMemoria
    {
        public uint Tamanho;
        public uint CargaDeMemoria;
        public ulong TotalFisica;
        public ulong FisicaLivre;
        public ulong TotalDaPaginacao;
        public ulong PaginacaoLivre;
        public ulong TotalVirtual;
        public ulong VirtualLivre;
        public ulong VirtualEstendidaLivre;
    }

    [LibraryImport("kernel32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool GlobalMemoryStatusEx(ref EstadoDaMemoria estado);
}
