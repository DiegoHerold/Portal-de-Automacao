using System.ComponentModel;
using System.Diagnostics;
using Biason.Agent.Comum;

namespace Biason.Agent.Service;

/// <summary>
/// O vigia (plano, seção 4): sobe o núcleo, confere que ele está vivo e o reinicia se cair ou travar, com espera
/// crescente (1, 5, 15 e 60 s). Se o próprio serviço cair, a recuperação do Windows (configurada pelo instalador)
/// sobe de novo em 5, 15 e 60 s. Para parar o núcleo, fecha a entrada padrão dele e espera; se não sair, mata.
/// </summary>
/// <remarks>
/// Fase 4: antes de cada partida, <see cref="VersoesDoVigia"/> escolhe o núcleo (a versão apontada, conferida, ou o do
/// instalador). O núcleo que sai com <see cref="CodigosDeSaida.TrocarDeVersao"/> sobe de novo na hora, já na versão
/// nova. Versão em observação que cai, trava ou não conecta volta para a anterior, também na hora.
/// </remarks>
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
    private readonly VersoesDoVigia _versoes;

    public Vigia(ConfiguracaoDoVigia config, Registro registro, TimeProvider relogio)
    {
        _config = config;
        _registro = registro;
        _relogio = relogio;
        _versoes = new VersoesDoVigia(config, registro, relogio);
    }

    public async Task ExecutarAsync(CancellationToken parar)
    {
        _registro.Importante(Nivel.Info, 2000, "vigia.iniciado", "Serviço Portal Biason iniciado", new { nucleo = _config.Nucleo });
        using var trabalho = new TrabalhoDoNucleo();
        int falhasSeguidas = 0;
        while (!parar.IsCancellationRequested)
        {
            NucleoEscolhido escolhido = _versoes.Escolher();
            DateTimeOffset subiuEm = _relogio.GetUtcNow();
            Rodada rodada = await RodarUmaVezAsync(trabalho, escolhido, parar);
            if (parar.IsCancellationRequested)
            {
                break;
            }

            if (rodada.Saida == CodigosDeSaida.TrocarDeVersao || rodada.Voltou)
            {
                // Troca de versão pedida pelo núcleo, ou volta para a anterior: sobe já, sem espera.
                falhasSeguidas = 0;
                continue;
            }

            if (_versoes.VoltarSeEmObservacao(escolhido, rodada.Travou ? VersoesDoVigia.NucleoTravou : VersoesDoVigia.NucleoCaiu))
            {
                falhasSeguidas = 0;
                continue;
            }

            bool ficouDePe = _relogio.GetUtcNow() - subiuEm >= SaudavelDepoisDe;
            falhasSeguidas = ficouDePe ? 0 : falhasSeguidas + 1;
            TimeSpan espera = Esperas[Math.Min(falhasSeguidas, Esperas.Length - 1)];
            _registro.Importante(
                Nivel.Aviso,
                2001,
                "vigia.nucleo_caiu",
                $"O núcleo do Portal Biason parou (saída {rodada.Saida?.ToString() ?? "?"}); subindo de novo em {espera.TotalSeconds:0} s",
                new { saida = rodada.Saida, falhas_seguidas = falhasSeguidas, versao = escolhido.Versao });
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

    /// <summary>Como terminou uma partida do núcleo.</summary>
    private readonly record struct Rodada(int? Saida, bool Travou, bool Voltou);

    /// <summary>Sobe o núcleo e espera ele sair, travar, a observação decidir ou o serviço parar.</summary>
    private async Task<Rodada> RodarUmaVezAsync(TrabalhoDoNucleo trabalho, NucleoEscolhido escolhido, CancellationToken parar)
    {
        using Process? nucleo = Subir(trabalho, escolhido);
        if (nucleo is null)
        {
            bool voltou = _versoes.VoltarSeEmObservacao(escolhido, VersoesDoVigia.NucleoCaiu);
            return new Rodada(null, false, voltou);
        }

        DateTimeOffset subiuEm = _relogio.GetUtcNow();
        bool travou = false;
        using var conferencia = new PeriodicTimer(TimeSpan.FromSeconds(5), _relogio);
        Task saiu = nucleo.WaitForExitAsync(CancellationToken.None);
        while (!saiu.IsCompleted)
        {
            Task tique = conferencia.WaitForNextTickAsync(parar).AsTask();
            await Task.WhenAny(saiu, tique);
            if (parar.IsCancellationRequested)
            {
                await PararAsync(nucleo);
                return new Rodada(nucleo.HasExited ? nucleo.ExitCode : null, false, false);
            }

            if (saiu.IsCompleted)
            {
                break;
            }

            DecisaoDaObservacao decisao = _versoes.Observar(escolhido);
            if (decisao is DecisaoDaObservacao.VoltarNaoConectou or DecisaoDaObservacao.VoltarAutoTesteFalhou)
            {
                bool naoConectou = decisao == DecisaoDaObservacao.VoltarNaoConectou;
                _registro.Aviso(
                    naoConectou ? "vigia.nao_conectou" : "vigia.auto_teste_falhou",
                    naoConectou ? "a versão nova não conectou ao Portal no prazo; voltando para a anterior"
                        : "a versão nova falhou no auto-teste (eco); voltando para a anterior",
                    new { versao = escolhido.Versao, prazo_s = _versoes.ConectarEm.TotalSeconds });
                await PararAsync(nucleo);
                _versoes.VoltarSeEmObservacao(escolhido, naoConectou ? VersoesDoVigia.NucleoNaoConectou : VersoesDoVigia.AutoTesteFalhou);
                return new Rodada(nucleo.HasExited ? nucleo.ExitCode : null, false, true);
            }

            if (Travado(subiuEm))
            {
                _registro.Importante(Nivel.Aviso, 2003, "vigia.nucleo_travado", "O núcleo parou de marcar que está vivo; reiniciando",
                    new { pid = nucleo.Id, versao = escolhido.Versao, sem_sinal_ha_s = (int)_config.TravadoDepoisDe.TotalSeconds });
                travou = true;
                Matar(nucleo);
            }
        }

        await saiu;
        return new Rodada(nucleo.ExitCode, travou, false);
    }

    private Process? Subir(TrabalhoDoNucleo trabalho, NucleoEscolhido escolhido)
    {
        var inicio = new ProcessStartInfo(escolhido.Executavel)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            WorkingDirectory = Path.GetDirectoryName(escolhido.Executavel) ?? AppContext.BaseDirectory,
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

            _registro.Info("vigia.nucleo_subiu", "núcleo iniciado", new { pid = processo.Id, versao = escolhido.Versao ?? "instalador" });
            return processo;
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException or FileNotFoundException)
        {
            _registro.Importante(Nivel.Erro, 2004, "vigia.nucleo_nao_subiu", $"O núcleo não subiu: {ex.Message}",
                new { erro = ex.GetType().FullName, versao = escolhido.Versao, executavel = Path.GetFileName(escolhido.Executavel) });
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
            _registro.Aviso("vigia.nucleo_nao_parou", "o núcleo não parou a tempo; encerrado à força",
                new { pid = nucleo.Id, espera_s = (int)EsperaParaParar.TotalSeconds });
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
