using System.Collections.Concurrent;
using System.Diagnostics;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session.Tests;

/// <summary>O núcleo pede, o host lança num Job Object e conta como acabou.</summary>
public sealed class LancamentoTests
{
    [Fact]
    public async Task Lanca_o_powershell_captura_a_saida_e_termina_normal_com_o_codigo()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        var saida = new ConcurrentQueue<LinhaDeSaida>();

        Lancamento lancamento = await bancada.Servidor.LancarAsync(
            bancada.PowerShellCom("normal", "Write-Output ola; [Console]::Error.WriteLine('no erro'); exit 7", saida: saida),
            CancellationToken.None);
        Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.True(lancamento.Pid > 0);
        Assert.Equal(new Termino(7, MotivoDoTermino.Normal), termino);
        Assert.Contains(new LinhaDeSaida(FluxoDeSaida.Stdout, "ola"), saida);
        Assert.Contains(new LinhaDeSaida(FluxoDeSaida.Stderr, "no erro"), saida);
        Assert.Empty(bancada.Host.PidsEmExecucao);
    }

    [Fact]
    public async Task O_ambiente_e_o_minimo_mais_o_do_nucleo_e_o_temp_fica_na_pasta_de_trabalho()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        Environment.SetEnvironmentVariable("PORTAL_BIASON_TESTE_DO_HOST", "nao deve passar");
        var saida = new ConcurrentQueue<LinhaDeSaida>();
        PedidoDeLancamento pedido = bancada.PowerShellCom(
            "ambiente",
            "Write-Output \"temp=$env:TEMP\"; Write-Output \"nucleo=$env:DO_NUCLEO\"; Write-Output \"host=$env:PORTAL_BIASON_TESTE_DO_HOST\"; Write-Output \"path=$env:PATH\"",
            saida: saida) with
        {
            Ambiente = new Dictionary<string, string> { ["DO_NUCLEO"] = "valor" },
        };

        Lancamento lancamento = await bancada.Servidor.LancarAsync(pedido, CancellationToken.None);
        await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        string[] linhas = [.. saida.Select(l => l.Linha)];
        Assert.Contains($"temp={Path.Combine(pedido.PastaDeTrabalho, "tmp")}", linhas);
        Assert.Contains("nucleo=valor", linhas);
        Assert.Contains("host=", linhas);
        string path = linhas.Single(l => l.StartsWith("path=", StringComparison.Ordinal));
        Assert.DoesNotContain("dotnet", path, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public async Task Parar_mata_o_filho_e_o_neto()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        (Lancamento lancamento, Process filho, Process neto) = await bancada.LancarArvoreAsync("arvore");
        using (filho)
        using (neto)
        {
            Assert.True(await bancada.Servidor.PararAsync(lancamento.Id));
            Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

            Assert.Equal(MotivoDoTermino.Parado, termino.Motivo);
            Assert.True(filho.WaitForExit(10_000), "o filho continuou vivo");
            Assert.True(neto.WaitForExit(10_000), "o neto continuou vivo");
        }

        Assert.False(await bancada.Servidor.PararAsync(lancamento.Id));
    }

    [Fact]
    public async Task Passar_do_tempo_maximo_encerra_com_motivo_tempo()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        var relogio = Stopwatch.StartNew();

        Lancamento lancamento = await bancada.Servidor.LancarAsync(
            bancada.PowerShellCom("tempo", "Start-Sleep -Seconds 120", Bancada.Limites(tempoMaximoS: 2)),
            CancellationToken.None);
        Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.Equal(MotivoDoTermino.Tempo, termino.Motivo);
        Assert.Equal((int)Execucao.CodigoAoEncerrar, termino.CodigoDeSaida);
        Assert.True(relogio.Elapsed < TimeSpan.FromSeconds(30));
    }

    [Fact]
    public async Task Passar_do_limite_de_processos_encerra_com_motivo_processos()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        const string script = """
            1..30 | ForEach-Object { Start-Process -FilePath "$env:SystemRoot\System32\PING.EXE" -ArgumentList '-n','60','127.0.0.1' -WindowStyle Hidden }
            Start-Sleep -Seconds 120
            """;

        Lancamento lancamento = await bancada.Servidor.LancarAsync(
            bancada.PowerShellCom("processos", script, Bancada.Limites(processos: 4)),
            CancellationToken.None);
        Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.Equal(MotivoDoTermino.Processos, termino.Motivo);
    }

    [Fact]
    public async Task Passar_do_limite_de_memoria_encerra_com_motivo_memoria()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        const string script = """
            $lista = New-Object System.Collections.ArrayList
            try { while ($true) { [void]$lista.Add((New-Object byte[] (20MB))) } } catch { Start-Sleep -Seconds 120 }
            """;

        Lancamento lancamento = await bancada.Servidor.LancarAsync(
            bancada.PowerShellCom("memoria", script, Bancada.Limites(memoriaMb: 400)),
            CancellationToken.None);
        Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.Equal(MotivoDoTermino.Memoria, termino.Motivo);
    }

    [Fact]
    public async Task Saida_demais_por_segundo_e_descartada_com_um_aviso()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        var saida = new ConcurrentQueue<LinhaDeSaida>();
        const string script = """
            [Console]::Out.WriteLine('x' * 20000)
            for ($i = 0; $i -lt 5000; $i++) { [Console]::Out.WriteLine("l$i") }
            """;

        Lancamento lancamento = await bancada.Servidor.LancarAsync(bancada.PowerShellCom("muita", script, saida: saida), CancellationToken.None);
        await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);

        Assert.True(saida.Count < 5000, $"chegaram {saida.Count} linhas");
        Assert.Contains(saida, l => l.Linha == LeitorDeSaida.AvisoDeDescarte);
        LinhaDeSaida cortada = saida.First();
        Assert.EndsWith(LeitorDeSaida.MarcaDeCorte, cortada.Linha, StringComparison.Ordinal);
        Assert.Equal(ProtocoloDaSessao.TamanhoMaximoDaLinhaDeSaida + LeitorDeSaida.MarcaDeCorte.Length, cortada.Linha.Length);
    }

    [Fact]
    public async Task Host_que_cai_mata_a_arvore_e_o_nucleo_ve_host_caiu()
    {
        await using Bancada bancada = await Bancada.CriarAsync();
        (Lancamento lancamento, Process filho, Process neto) = await bancada.LancarArvoreAsync("queda");
        using (filho)
        using (neto)
        {
            await bancada.PararHostAsync();

            Termino termino = await lancamento.TerminouAsync().WaitAsync(Bancada.Espera);
            Assert.Equal(new Termino(null, MotivoDoTermino.HostCaiu), termino);
            Assert.True(filho.WaitForExit(10_000), "o filho continuou vivo");
            Assert.True(neto.WaitForExit(10_000), "o neto continuou vivo");
        }

        Assert.Empty(bancada.Servidor.HostsConectados);
    }

    [Fact]
    public async Task Sem_host_o_nucleo_recebe_sem_host_de_sessao()
    {
        await using Bancada bancada = await Bancada.CriarAsync(conectarHost: false);

        FalhaAoLancarException falha = await Assert.ThrowsAsync<FalhaAoLancarException>(
            () => bancada.Servidor.LancarAsync(bancada.PowerShellCom("sem-host", "exit 0"), CancellationToken.None));

        Assert.Equal(CodigosDeFalha.SemHostDeSessao, falha.Codigo);
    }
}
