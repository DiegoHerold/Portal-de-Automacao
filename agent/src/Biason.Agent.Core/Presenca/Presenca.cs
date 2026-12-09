using System.Runtime.InteropServices;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core;

/// <summary>
/// O que o Agent conta de si: o sinal de vida (<c>agent.heartbeat</c>) e as capacidades
/// (<c>agent.capabilities.updated</c>). Fase 5: com o host de sessão conectado, os pools dizem quanto a máquina aguenta
/// (tela sozinha, navegador e segundo plano até o limite) e <c>agent.execution</c> fica disponível; sem ele, tudo zerado
/// e o Portal não oferece trabalho.
/// </summary>
public static partial class Presenca
{
    /// <summary>O que uma oferta pode exigir desta versão (<c>required_capabilities</c>); outra chave é recusada.</summary>
    public static readonly IReadOnlySet<string> CapacidadesDeExecucao = new HashSet<string>(StringComparer.Ordinal)
    {
        "agent.execution", "agent.background_execution", "windows.desktop", "windows.powershell",
    };

    private static readonly DateTimeOffset InicioDasRevisoes = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    /// <param name="revisaoAplicada">A última revisão do estado desejado aplicada por inteiro (a do <c>agent.connect</c>).</param>
    public static JsonObject SinalDeVida(DateTimeOffset agoraNoPortal, string versao, TimeSpan noAr, string pastaDeDados, long revisaoAplicada,
                                         GerenteDeExecucoes? execucoes = null)
    {
        var pool = () => new JsonObject { ["recommended_total"] = 0, ["used"] = 0, ["reserved"] = 0 };
        var rodando = new JsonArray();
        foreach (string tentativa in execucoes?.Rodando.Take(50) ?? [])
        {
            rodando.Add(tentativa);
        }

        bool tela = execucoes?.TemTela == true;
        return new JsonObject
        {
            ["observed_at"] = Tempo.Formatar(agoraNoPortal),
            ["agent_version"] = versao,
            ["uptime_seconds"] = (long)Math.Max(0, noAr.TotalSeconds),
            ["health"] = "healthy",
            ["resources"] = Recursos(pastaDeDados),
            ["interactive_session"] = tela
                ? new JsonObject { ["available"] = true, ["locked"] = false, ["session_type"] = "console" }
                : new JsonObject { ["available"] = false, ["session_type"] = "none" },
            ["pools"] = execucoes?.Pools() ?? new JsonObject { ["interactive"] = pool(), ["browser"] = pool(), ["background"] = pool() },
            ["running_attempts"] = rodando,
            ["desired_state_revision_applied"] = Math.Max(0, revisaoAplicada),
        };
    }

    /// <summary>A memória física total (o inventário usa); <c>null</c> se o Windows não disse.</summary>
    internal static long? MemoriaTotalMb()
    {
        var memoria = new EstadoDaMemoria { Tamanho = (uint)Marshal.SizeOf<EstadoDaMemoria>() };
        return GlobalMemoryStatusEx(ref memoria) ? (long)(memoria.TotalFisica / (1024 * 1024)) : null;
    }

    /// <summary>A lista inteira. A revisão cresce com o tempo, então nunca volta atrás quando o núcleo reinicia.</summary>
    public static JsonObject Capacidades(DateTimeOffset agoraNoPortal, string versao, bool noTpm, bool executa = false)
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
                executa
                    ? new JsonObject { ["key"] = "agent.execution", ["status"] = "available", ["observed_at"] = agora }
                    : new JsonObject
                    {
                        ["key"] = "agent.execution",
                        ["status"] = "unavailable",
                        ["attributes"] = new JsonObject { ["motivo"] = "nenhuma sessão desta máquina está pronta para executar" },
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
