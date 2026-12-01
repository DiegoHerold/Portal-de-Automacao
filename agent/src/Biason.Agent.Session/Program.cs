using Biason.Agent.Comum;
using Biason.Agent.Session;

// O host de sessão. Sobe no logon de quem entra no Windows (HKLM Run, e o ícone também o inicia) e fica conectado ao
// núcleo pelo pipe da sessão; o núcleo só aceita o da conta que executa, a de quem instalou (ADR-037). Sem janela.
//
//   PortalBiason.Sessao [--config PortalBiason.Sessao.json] [--pipe PortalBiason.Sessao]
//                       [--servidor-esperado <SID>]... [--pasta-permitida <caminho>]... [--logs <pasta>]

ConfiguracaoDoHost config;
try
{
    config = ConfiguracaoDoHost.Ler(args);
}
#pragma warning disable CA1031 // Configuração ruim: sai com código 2 (não há console; o código fica no Agendador).
catch (Exception)
#pragma warning restore CA1031
{
    return 2;
}

// Um host por sessão: o segundo sai na hora.
using var unico = new Mutex(initiallyOwned: true, $@"Local\{config.NomeDoPipe}.Host", out bool primeiro);
if (!primeiro)
{
    return 3;
}

var parar = new CancellationTokenSource();
AppDomain.CurrentDomain.ProcessExit += (_, _) => parar.Cancel();

using var registro = new Registro(config.PastaDosLogs, "sessao", TimeProvider.System, noConsole: false, noWindows: false);
registro.Info("sessao.iniciou", "host de sessão iniciou", new
{
    pipe = config.NomeDoPipe,
    servidores = config.ServidoresEsperados.Select(s => s.Value),
    pastas = config.PastasPermitidas,
});

await using (var host = new HostDaSessao(config, registro))
{
    try
    {
        await host.RodarAsync(parar.Token);
    }
    catch (OperationCanceledException)
    {
    }
}

registro.Info("sessao.parou", "host de sessão parou");
return 0;
