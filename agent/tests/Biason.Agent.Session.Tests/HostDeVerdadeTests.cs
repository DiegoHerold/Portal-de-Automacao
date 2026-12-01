using System.Diagnostics;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session.Tests;

/// <summary>O <c>PortalBiason.Sessao.exe</c> de verdade, num processo à parte.</summary>
public sealed class HostDeVerdadeTests
{
    [Fact]
    public async Task Host_morto_de_repente_leva_a_arvore_junto()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        using Process host = IniciarHost(bancada);
        try
        {
            using var espera = new CancellationTokenSource(Bancada.Espera);
            HostConectado conectado = await bancada.Servidor.EsperarHostAsync(null, espera.Token);
            Assert.Equal(host.Id, conectado.Pid);

            (Lancamento lancamento, Process filho, Process neto) = await bancada.LancarArvoreAsync("morte");
            using (filho)
            using (neto)
            {
                // Sem aviso nenhum: o Windows fecha o handle do job e o KILL_ON_JOB_CLOSE mata a árvore.
                host.Kill();

                Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);
                Assert.Equal(MotivoDoTermino.HostCaiu, termino.Motivo);
                Assert.True(filho.WaitForExit(10_000), "o filho continuou vivo");
                Assert.True(neto.WaitForExit(10_000), "o neto continuou vivo");
            }
        }
        finally
        {
            if (!host.HasExited)
            {
                host.Kill();
            }
        }
    }

    [Fact]
    public async Task Segundo_host_na_mesma_sessao_sai_sem_conectar()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);
        using Process primeiro = IniciarHost(bancada);
        try
        {
            using var espera = new CancellationTokenSource(Bancada.Espera);
            await bancada.Servidor.EsperarHostAsync(null, espera.Token);

            using Process segundo = IniciarHost(bancada);
            Assert.True(segundo.WaitForExit(30_000));
            Assert.Equal(3, segundo.ExitCode);
            Assert.Equal(primeiro.Id, Assert.Single(bancada.Servidor.HostsConectados).Pid);
        }
        finally
        {
            primeiro.Kill();
        }
    }

    private static Process IniciarHost(Bancada bancada)
    {
        string exe = Path.Combine(AppContext.BaseDirectory, "PortalBiason.Sessao.exe");
        var info = new ProcessStartInfo(exe) { UseShellExecute = false, CreateNoWindow = true };
        foreach (string argumento in new[]
        {
            "--pipe", bancada.Pipe,
            "--servidor-esperado", Bancada.Eu.Value,
            "--pasta-permitida", bancada.Raiz,
            "--pasta-permitida", Bancada.PowerShell,
            "--logs", Path.Combine(bancada.Raiz, "logs-do-exe"),
        })
        {
            info.ArgumentList.Add(argumento);
        }

        return Process.Start(info)!;
    }
}
