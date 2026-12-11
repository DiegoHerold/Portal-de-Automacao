using System.ServiceProcess;
using Biason.Agent.Comum;
using Biason.Agent.Service;

// O serviço "Portal Biason" (o vigia). Como serviço, lê o que o instalador gravou. Em primeiro plano, para testes:
//
//   PortalBiason.Servico --console --nucleo C:\...\PortalBiason.Nucleo.exe --dados C:\pasta --portal https://... --ca ca.pem
//                        [--travado-depois-de 90] [o resto vai igual para o núcleo]
//
// Em primeiro plano, para quando a entrada padrão fecha (como o núcleo) ou com Ctrl+C.

bool emPrimeiroPlano = args.Contains("--console");
ConfiguracaoDoVigia config;
try
{
    config = emPrimeiroPlano ? ConfiguracaoDoVigia.DaLinhaDeComando(args) : ConfiguracaoDoVigia.DoInstalador();
}
catch (Exception ex) when (ex is ArgumentException or InvalidOperationException or IOException or FormatException)
{
    Console.Error.WriteLine($"configuração inválida: {ex.Message}");
    using var registroDoErro = new Registro(
        Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData), "Portal Biason", "logs"),
        "vigia",
        TimeProvider.System,
        noConsole: false,
        noWindows: !emPrimeiroPlano);
    registroDoErro.Importante(Nivel.Erro, 2005, "vigia.configuracao", $"O serviço Portal Biason não achou a configuração: {ex.Message}",
        new { erro = ex.GetType().FullName });
    return 2;
}

using var registro = new Registro(config.PastaDosLogs, "vigia", TimeProvider.System, config.LogNoConsole, config.LogDoWindows);
if (!emPrimeiroPlano)
{
    ServiceBase.Run(new ServicoDoWindows(config, registro));
    return 0;
}

// Em primeiro plano: Ctrl+C ou a entrada padrão fechada param o vigia (e ele, o núcleo).
var parar = new CancellationTokenSource();
Console.CancelKeyPress += (_, evento) =>
{
    evento.Cancel = true;
    parar.Cancel();
};
_ = Task.Run(() =>
{
    while (Console.In.Read() != -1)
    {
    }

    parar.Cancel();
});
await new Vigia(config, registro, TimeProvider.System).ExecutarAsync(parar.Token);
return 0;
