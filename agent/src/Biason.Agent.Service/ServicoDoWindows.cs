using System.ComponentModel;
using System.Diagnostics;
using System.ServiceProcess;
using Biason.Agent.Comum;

namespace Biason.Agent.Service;

/// <summary>
/// O serviço "Portal Biason" no Windows: liga e desliga o <see cref="Vigia"/>. Tem um comando a mais:
/// <c>sc control PortalBiason 200</c> apaga a chave do TPM. O instalador manda esse comando na desinstalação, antes de
/// parar o serviço: como LocalService, o Windows não deixa criar chave de máquina no TPM, então a chave é do usuário do
/// serviço e só ele (não o instalador, que roda como SYSTEM) a apaga.
/// </summary>
public sealed class ServicoDoWindows : ServiceBase
{
    public const int ComandoApagarIdentidade = 200;

    private static readonly TimeSpan EsperaDaLimpeza = TimeSpan.FromSeconds(20);

    private readonly ConfiguracaoDoVigia _config;
    private readonly Registro _registro;
    private readonly Vigia _vigia;
    private CancellationTokenSource? _parar;
    private Task? _rodando;

    public ServicoDoWindows(ConfiguracaoDoVigia config, Registro registro)
    {
        _config = config;
        _registro = registro;
        _vigia = new Vigia(config, registro, TimeProvider.System);
        ServiceName = ConfiguracaoDoVigia.NomeDoServico;
        CanStop = true;
        CanShutdown = true;
    }

    protected override void OnStart(string[] args)
    {
        _parar = new CancellationTokenSource();
        _rodando = Task.Run(() => _vigia.ExecutarAsync(_parar.Token));
    }

    protected override void OnStop() => Parar();

    protected override void OnShutdown() => Parar();

    private void Parar()
    {
        _parar?.Cancel();
        // O vigia dá ao núcleo 15 s para sair por conta própria; depois encerra.
        _rodando?.Wait(Vigia.EsperaParaParar + TimeSpan.FromSeconds(10));
    }

    protected override void OnCustomCommand(int command)
    {
        if (command != ComandoApagarIdentidade)
        {
            base.OnCustomCommand(command);
            return;
        }

        // Síncrono de propósito: o "sc control" só volta quando isto termina, e o instalador só então para o serviço.
        var inicio = new ProcessStartInfo(_config.Nucleo) { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true };
        inicio.ArgumentList.Add("--apagar-identidade");
        inicio.ArgumentList.Add("--dados");
        inicio.ArgumentList.Add(_config.PastaDeDados);
        try
        {
            using Process limpeza = Process.Start(inicio) ?? throw new InvalidOperationException("a limpeza não subiu");
            string saida = limpeza.StandardOutput.ReadToEnd().Trim();
            bool terminou = limpeza.WaitForExit(EsperaDaLimpeza);
            _registro.Importante(Nivel.Info, 2006, "vigia.identidade_apagada", $"Desinstalação: {saida}", new { terminou });
        }
        catch (Exception ex) when (ex is Win32Exception or InvalidOperationException)
        {
            _registro.Importante(Nivel.Erro, 2007, "vigia.limpeza_falhou", $"Desinstalação: não deu para apagar a chave do TPM ({ex.Message})",
                new { erro = ex.GetType().FullName, hresult = ex.HResult });
        }
    }
}
