using Biason.Agent.Comum;
using Biason.Agent.Core;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Identidade;

// O núcleo do Agent. Quem o sobe é o vigia (o serviço "Portal Biason"); nos testes, a linha de comando.
//
//   PortalBiason.Nucleo --portal https://portal --ca portal-ca.pem --dados "C:\ProgramData\Portal Biason"
//                     [--identidade software] [--nome MAQUINA] [--console] [--log-do-windows]
//                     [--parar-quando-entrada-fechar] [--espera-depois-de-substituida 600]
//                     [--contas-que-executam SID[,SID]] [--pipe-da-sessao PortalBiason.Sessao] [--pipe-da-janela PortalBiason.Janela]
//   PortalBiason.Nucleo --apagar-identidade --dados "C:\ProgramData\Portal Biason"   (desinstalação)
//   PortalBiason.Nucleo --versao

if (args.Contains("--versao"))
{
    Console.WriteLine(Nucleo.Versao);
    return 0;
}

if (args.Contains("--apagar-identidade"))
{
    int indice = Array.IndexOf(args, "--dados");
    if (indice < 0 || indice + 1 >= args.Length)
    {
        Console.Error.WriteLine("falta --dados");
        return 2;
    }

    bool apagou = IdentidadeLocal.ApagarChave(Path.Combine(args[indice + 1], "estado"));
    Console.WriteLine(apagou ? "chave do TPM apagada" : "nenhuma chave do TPM para apagar");
    return 0;
}

Configuracao config;
try
{
    config = Configuracao.LerArgumentos(args);
}
catch (Exception ex) when (ex is ArgumentException or FormatException)
{
    Console.Error.WriteLine($"configuração inválida: {ex.Message}");
    return 2;
}

// Não é descartado: o fim do processo e a leitura da entrada podem pedir para parar depois que o laço já acabou.
var parar = new CancellationTokenSource();
Console.CancelKeyPress += (_, evento) =>
{
    evento.Cancel = true;
    parar.Cancel();
};
AppDomain.CurrentDomain.ProcessExit += (_, _) => parar.Cancel();
if (config.PararQuandoEntradaFechar)
{
    // O vigia pede para parar fechando a entrada padrão.
    _ = Task.Run(() =>
    {
        while (Console.In.Read() != -1)
        {
        }

        parar.Cancel();
    });
}

using var registro = new Registro(config.PastaDosLogs, "nucleo", TimeProvider.System, config.LogNoConsole, config.LogDoWindows);
try
{
    // Fase 5: com contas que executam configuradas, o pipe do host de sessão abre e o Agent passa a aceitar ofertas.
    await using LancadorPeloHost? lancador = config.ContasQueExecutam.Count > 0 ? new LancadorPeloHost(config, registro) : null;
    if (lancador is not null)
    {
        await lancador.IniciarAsync(parar.Token);
    }

    // Fase 5b: a janela do Portal Biason roda as pastas locais que a pessoa confirmou; as mesmas contas.
    await using ServidorDaJanela? janela = lancador is null ? null : new ServidorDaJanela(
        config.PipeDaJanela,
        config.ContasQueExecutam.Select(sid => new System.Security.Principal.SecurityIdentifier(sid)),
        LancadorPeloHost.DonoDosPipes(),
        registro,
        TimeProvider.System);
    if (janela is not null)
    {
        await janela.IniciarAsync(parar.Token);
    }

    var nucleo = new Nucleo(config, TimeProvider.System, registro, lancador, janela);
    return await nucleo.ExecutarAsync(parar.Token);
}
catch (Exception ex) when (!parar.IsCancellationRequested)
{
    registro.Importante(Nivel.Erro, 1010, "nucleo.falhou", $"O núcleo parou com erro: {ex.GetType().Name}: {ex.Message}",
        new { erro = ex.GetType().FullName, hresult = ex.HResult });
    return 1;
}
