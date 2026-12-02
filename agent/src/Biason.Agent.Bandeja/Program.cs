namespace Biason.Agent.Bandeja;

/// <summary>
/// O ícone do Portal Biason. Sobe sozinho quando alguém entra no Windows (o instalador grava em HKLM\...\Run).
/// <list type="bullet">
/// <item><c>PortalBiason.Icone.exe</c>: só o ícone;</item>
/// <item><c>PortalBiason.Icone.exe --mostrar</c>: o ícone e a janela (o fim do instalador abre assim, para mostrar o
/// código);</item>
/// <item><c>PortalBiason.Icone.exe --janela</c>: o ícone e a janela da máquina (ADR-033).</item>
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
        bool janela = args.Contains("--janela");
        int captura = Array.IndexOf(args, "--captura");
        if (captura >= 0 && captura + 1 < args.Length)
        {
            // Só para conferir o visual (testes, documentação): desenha a janela numa imagem e sai, sem ícone.
            int status = Array.IndexOf(args, "--status");
            Capturar(args[captura + 1], status >= 0 && status + 1 < args.Length ? args[status + 1] : StatusDoAgent.Arquivo);
            return;
        }

        using var unico = new Mutex(initiallyOwned: true, @"Local\PortalBiasonIcone", out bool primeiraCopia);
        using var pedidoParaMostrar = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\PortalBiasonIcone.Mostrar");
        using var pedidoDaJanela = new EventWaitHandle(false, EventResetMode.AutoReset, @"Local\PortalBiasonIcone.Janela");
        if (!primeiraCopia)
        {
            if (mostrar)
            {
                pedidoParaMostrar.Set();
            }

            if (janela)
            {
                pedidoDaJanela.Set();
            }

            return;
        }

        IniciarHostDeSessao();
        ApplicationConfiguration.Initialize();
        Application.Run(new ContextoDaBandeja(pedidoParaMostrar, pedidoDaJanela, mostrar, janela));
        GC.KeepAlive(unico);
    }

    private static void Capturar(string arquivo, string status)
    {
        ApplicationConfiguration.Initialize();
        using var janela = new AreaDeTrabalho { StartPosition = FormStartPosition.Manual, Location = new Point(-4000, -4000), ShowInTaskbar = false };
        janela.Mostrar(StatusDoAgent.Ler(status) with { AgentId = null }); // sem a página do Portal: só a casca nativa
        janela.Show();
        Application.DoEvents();
        using var imagem = new Bitmap(janela.Width, janela.Height);
        janela.DrawToBitmap(imagem, new Rectangle(Point.Empty, janela.Size));
        imagem.Save(arquivo, System.Drawing.Imaging.ImageFormat.Png);
    }

    /// <summary>
    /// O host de sessão (ADR-037) sobe no logon pelo HKLM Run; logo depois de instalar não houve logon, então o ícone
    /// (que o instalador abre) também o inicia. Já rodando nesta sessão, a segunda cópia sai sozinha.
    /// </summary>
    private static void IniciarHostDeSessao()
    {
        string host = Path.Combine(AppContext.BaseDirectory, "sessao", "PortalBiason.Sessao.exe");
        if (!File.Exists(host))
        {
            return;
        }

        try
        {
            using var processo = System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(host) { UseShellExecute = false, CreateNoWindow = true });
        }
        catch (System.ComponentModel.Win32Exception)
        {
            // Sem o host, a máquina só não executa automações; o ícone segue mostrando a situação.
        }
    }
}
