namespace Biason.Agent.Bandeja;

/// <summary>
/// O ícone do Portal Biason. Sobe sozinho quando alguém entra no Windows (o instalador grava em HKLM\...\Run).
/// <list type="bullet">
/// <item><c>PortalBiason.Icone.exe</c>: só o ícone;</item>
/// <item><c>PortalBiason.Icone.exe --mostrar</c>: o ícone e a janela (o fim do instalador abre assim, para mostrar o
/// código).</item>
/// </list>
/// Uma cópia por sessão: a segunda só pede para a primeira abrir a janela.
/// </summary>
internal static class Program
{
    // STA: a área de transferência (Copiar) e as janelas do Windows exigem. Sem o Main explícito, o .NET não aplica.
    [STAThread]
    private static void Main(string[] args)
    {
        bool mostrar = args.Contains("--mostrar");
        using var unico = new Mutex(initiallyOwned: true, @"Local\PortalBiasonIcone", out bool primeiraCopia);
        using var pedidoParaMostrar = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\PortalBiasonIcone.Mostrar");
        if (!primeiraCopia)
        {
            if (mostrar)
            {
                pedidoParaMostrar.Set();
            }

            return;
        }

        ApplicationConfiguration.Initialize();
        Application.Run(new ContextoDaBandeja(pedidoParaMostrar, mostrar));
        GC.KeepAlive(unico);
    }
}
