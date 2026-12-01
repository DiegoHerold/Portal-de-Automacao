namespace Biason.Agent.Bandeja;

/// <summary>
/// O ícone na bandeja: a cor diz a situação (verde conectado, âmbar esperando ou sem conexão, vermelho revogado ou em
/// quarentena, cinza parado). Avisa quando a situação muda e abre a janela com um clique.
/// </summary>
internal sealed class ContextoDaBandeja : ApplicationContext
{
    private static readonly TimeSpan Intervalo = TimeSpan.FromSeconds(3);

    private readonly NotifyIcon _icone = new() { Visible = true };
    private readonly JanelaDoStatus _janela = new();
    private readonly System.Windows.Forms.Timer _relogio = new();
    private readonly ToolStripMenuItem _copiarCodigo = new("Copiar o código de conferência");
    private readonly RegisteredWaitHandle _esperaDoPedido;
    private readonly RegisteredWaitHandle _esperaDaJanela;
    private StatusDoAgent _status = new();
    private string? _situacaoAnterior;

    public ContextoDaBandeja(EventWaitHandle pedidoParaMostrar, EventWaitHandle pedidoDaJanela, bool mostrarAgora, bool janelaAgora)
    {
        var menu = new ContextMenuStrip();
        var abrir = new ToolStripMenuItem("Abrir o Portal Biason", null, (_, _) => MostrarJanela()) { Font = new Font(menu.Font, FontStyle.Bold) };
        _copiarCodigo.Click += (_, _) => _janela.CopiarCodigo();
        menu.Items.AddRange(
        [
            abrir,
            new ToolStripMenuItem("Automações desta máquina", null, (_, _) => AbrirAutomacoes()),
            _copiarCodigo,
            new ToolStripMenuItem("Abrir o Portal", null, (_, _) => JanelaDoStatus.AbrirPortal(_status.Portal)),
            new ToolStripSeparator(),
            new ToolStripMenuItem("Fechar o ícone", null, (_, _) => Sair()),
        ]);
        _icone.ContextMenuStrip = menu;
        _icone.MouseClick += (_, e) =>
        {
            if (e.Button == MouseButtons.Left)
            {
                MostrarJanela();
            }
        };
        _icone.BalloonTipClicked += (_, _) => MostrarJanela();

        // Outra cópia (o instalador, com --mostrar) pede para esta abrir a janela.
        _esperaDoPedido = ThreadPool.RegisterWaitForSingleObject(
            pedidoParaMostrar,
            (_, _) => _janela.BeginInvoke(MostrarJanela),
            null,
            Timeout.Infinite,
            executeOnlyOnce: false);
        // E "--janela" (o atalho "Portal Biason · esta máquina"): abre a janela da máquina.
        _esperaDaJanela = ThreadPool.RegisterWaitForSingleObject(
            pedidoDaJanela,
            (_, _) => _janela.BeginInvoke(AbrirAutomacoes),
            null,
            Timeout.Infinite,
            executeOnlyOnce: false);

        _relogio.Interval = (int)Intervalo.TotalMilliseconds;
        _relogio.Tick += (_, _) => Atualizar(avisar: true);
        _ = _janela.Handle; // cria a janela agora, para o BeginInvoke acima funcionar antes de ela aparecer
        Atualizar(avisar: false);
        _relogio.Start();
        if (mostrarAgora)
        {
            MostrarJanela();
        }

        if (janelaAgora)
        {
            AbrirAutomacoes();
        }
    }

    /// <summary>A janela da máquina (ADR-033), com a situação mais recente.</summary>
    private void AbrirAutomacoes()
    {
        _janela.Mostrar(_status);
        _janela.AbrirAutomacoes();
    }

    private void Atualizar(bool avisar)
    {
        _status = StatusDoAgent.Ler();
        DateTimeOffset agora = DateTimeOffset.UtcNow;
        Sinal sinal = _status.SinalEm(agora);
        _icone.Icon = Visual.IconeDo(sinal);
        string titulo = _status.TituloEm(agora);
        string dica = $"Portal Biason: {titulo}";
        _icone.Text = dica.Length > 127 ? dica[..127] : dica;
        _copiarCodigo.Enabled = !string.IsNullOrEmpty(_status.Codigo);
        if (_janela.Visible)
        {
            _janela.Mostrar(_status);
        }

        string situacao = _status.SemNoticia(agora) ? "sem_noticia" : _status.Situacao;
        if (avisar && situacao != _situacaoAnterior)
        {
            Avisar(situacao, titulo);
        }

        _situacaoAnterior = situacao;
    }

    /// <summary>Aviso do Windows só no que pede atenção de alguém.</summary>
    private void Avisar(string situacao, string titulo)
    {
        string? texto = situacao switch
        {
            "pendente" => $"Aprove esta máquina no Portal, em Máquinas, com o código {_status.Codigo}.",
            "conectado" when _situacaoAnterior is "pendente" => "Máquina aprovada: o Agent está conectado ao Portal.",
            "revogado" or "quarentena" or "recusado" => _status.Mensagem,
            "sem_noticia" => "O Agent não atualiza a situação há alguns minutos.",
            _ => null,
        };
        if (texto is null)
        {
            return;
        }

        ToolTipIcon tipo = situacao is "revogado" or "quarentena" or "recusado" ? ToolTipIcon.Warning : ToolTipIcon.Info;
        _icone.ShowBalloonTip(8000, $"Portal Biason: {titulo}", texto, tipo);
    }

    private void MostrarJanela()
    {
        _janela.Mostrar(_status);
        _janela.Show();
        if (_janela.WindowState == FormWindowState.Minimized)
        {
            _janela.WindowState = FormWindowState.Normal;
        }

        _janela.Activate();
    }

    private void Sair()
    {
        _relogio.Stop();
        _icone.Visible = false;
        ExitThread();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            _esperaDoPedido.Unregister(null);
            _esperaDaJanela.Unregister(null);
            _relogio.Dispose();
            _icone.Dispose();
            _janela.Dispose();
        }

        base.Dispose(disposing);
    }
}
