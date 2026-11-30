using System.ComponentModel;
using System.Diagnostics;
using Biason.Agent.Comum;

namespace Biason.Agent.Service;

/// <summary>
/// O vigia (plano, seção 4): sobe o núcleo, confere que ele está vivo e o reinicia se cair ou travar, com espera
/// crescente (1, 5, 15 e 60 s). Se o próprio serviço cair, a recuperação do Windows (configurada pelo instalador)
/// sobe de novo em 5, 15 e 60 s. Para parar o núcleo, fecha a entrada padrão dele e espera; se não sair, mata.
/// </summary>
public sealed class Vigia
{
    public static readonly TimeSpan[] Esperas =
    [
        TimeSpan.FromSeconds(1),
        TimeSpan.FromSeconds(5),
        TimeSpan.FromSeconds(15),
        TimeSpan.FromSeconds(60),
    ];

    /// <summary>De pé por este tempo, a espera volta ao começo.</summary>
    public static readonly TimeSpan SaudavelDepoisDe = TimeSpan.FromMinutes(10);

    public static readonly TimeSpan EsperaParaParar = TimeSpan.FromSeconds(15);

    private readonly ConfiguracaoDoVigia _config;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;

    public Vigia(ConfiguracaoDoVigia config, Registro registro, TimeProvider relogio)
    {
        _config = config;
        _registro = registro;
        _relogio = relogio;
    }

    public async Task ExecutarAsync(CancellationToken parar)
    {
        _registro.Importante(Nivel.Info, 2000, "vigia.iniciado", "Serviço Portal Biason iniciado", new { nucleo = _config.Nucleo });
        using var trabalho = new TrabalhoDoNucleo();
        int falhasSeguidas = 0;
        while (!parar.IsCancellationRequested)
        {
            DateTimeOffset subiuEm = _relogio.GetUtcNow();
            int? saida = await RodarUmaVezAsync(trabalho, parar);
            if (parar.IsCancellationRequested)
            {
                break;
            }

            bool ficouDePe = _relogio.GetUtcNow() - subiuEm >= SaudavelDepoisDe;
            falhasSeguidas = ficouDePe ? 0 : falhasSeguidas + 1;
            TimeSpan espera = Esperas[Math.Min(falhasSeguidas, Esperas.Length - 1)];
            _registro.Importante(
                Nivel.Aviso,
                2001,
                "vigia.nucleo_caiu",
                $"O núcleo do Portal Biason parou (saída {saida?.ToString() ?? "?"}); subindo de novo em {espera.TotalSeconds:0} s",
                new { saida, falhas_seguidas = falhasSeguidas });
            try
            {
                await Task.Delay(espera, _relogio, parar);
            }
            catch (OperationCanceledException)
            {
                break;
            }
        }

        _registro.Importante(Nivel.Info, 2002, "vigia.parado", "Serviço Portal Biason parado");
    }

    /// <summary>Sobe o núcleo e espera ele sair, travar ou o serviço parar. Devolve o código de saída.</summary>
    private async Task<int?> RodarUmaVezAsync(TrabalhoDoNucleo trabalho, CancellationToken parar)
    {
        using Process? nucleo = Subir(trabalho);
        if (nucleo is null)
        {
            return null;
        }

        DateTimeOffset subiuEm = _relogio.GetUtcNow();
        using var conferencia = new PeriodicTimer(TimeSpan.FromSeconds(5), _relogio);
        Task saiu = nucleo.WaitForExitAsync(CancellationToken.None);
        while (!saiu.IsCompleted)
        {
            Task tique = conferencia.WaitForNextTickAsync(parar).AsTask();
            await Task.WhenAny(saiu, tique);
            if (parar.IsCancellationRequested)
            {
                await PararAsync(nucleo);
                return nucleo.HasExited ? nucleo.ExitCode : null;
            }

            if (!saiu.IsCompleted && Travado(subiuEm))
            {
                _registro.Importante(Nivel.Aviso, 2003, "vigia.nucleo_travado", "O núcleo parou de marcar que está vivo; reiniciando");
                Matar(nucleo);
            }
        }

        await saiu;
        return nucleo.ExitCode;
    }

    private Process? Subir(TrabalhoDoNucleo trabalho)
    {
        var inicio = new ProcessStartInfo(_config.Nucleo)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            WorkingDirectory = Path.GetDirectoryName(_config.Nucleo) ?? AppContext.BaseDirectory,
        };
        foreach (string argumento in _config.ArgumentosDoNucleo)
        {
            inicio.ArgumentList.Add(argumento);
        }

        try
        {
            Process processo = Process.Start(inicio) ?? throw new InvalidOperationException("o núcleo não subiu");
            try
            {
                trabalho.Incluir(processo);
            }
            catch (Win32Exception ex)
            {
                // Sem o Job Object o núcleo roda igual; só não morre junto se o vigia morrer de repente.
                _registro.Aviso("vigia.sem_job", "não deu para pôr o núcleo no Job Object", new { erro = ex.NativeErrorCode });
            }

            _registro.Info("vigia.nucleo_subiu", "núcleo iniciado", new { pid = processo.Id });
            return processo;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException)
        {
            _registro.Importante(Nivel.Erro, 2004, "vigia.nucleo_nao_subiu", $"O núcleo não subiu: {ex.Message}");
            return null;
        }
    }

    /// <summary>O núcleo marca <c>estado\vivo</c> a cada 15 s; sem marca recente (e já passado o prazo da partida), travou.</summary>
    private bool Travado(DateTimeOffset subiuEm)
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        if (agora - subiuEm < _config.TravadoDepoisDe)
        {
            return false;
        }

        var vivo = new FileInfo(_config.ArquivoDoVivo);
        DateTimeOffset ultima = vivo.Exists ? new DateTimeOffset(vivo.LastWriteTimeUtc, TimeSpan.Zero) : DateTimeOffset.MinValue;
        return agora - ultima > _config.TravadoDepoisDe;
    }

    private async Task PararAsync(Process nucleo)
    {
        if (nucleo.HasExited)
        {
            return;
        }

        try
        {
            nucleo.StandardInput.Close();
        }
        catch (IOException)
        {
        }

        using var limite = new CancellationTokenSource(EsperaParaParar);
        try
        {
            await nucleo.WaitForExitAsync(limite.Token);
            _registro.Info("vigia.nucleo_parou", "núcleo parado a pedido", new { saida = nucleo.ExitCode });
        }
        catch (OperationCanceledException)
        {
            _registro.Aviso("vigia.nucleo_nao_parou", "o núcleo não parou a tempo; encerrado à força");
            Matar(nucleo);
        }
    }

    private static void Matar(Process nucleo)
    {
        try
        {
            nucleo.Kill(entireProcessTree: true);
        }
        catch (InvalidOperationException)
        {
        }
        catch (Win32Exception)
        {
        }
    }
}
