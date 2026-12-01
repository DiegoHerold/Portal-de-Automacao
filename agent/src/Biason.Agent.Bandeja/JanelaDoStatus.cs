using System.Diagnostics;
using System.Globalization;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela do Portal Biason: a situação em destaque, o código de conferência (para aprovar em Máquinas) com o botão
/// Copiar, os dados da máquina e o caminho para o Portal. Fechar só esconde: o ícone continua na bandeja.
/// </summary>
/// <remarks>
/// Tudo em tabelas que se ajustam (nenhuma posição fixa em pixels): o Windows muda a escala por monitor (100%, 125%,
/// 150%) e a janela acompanha. As medidas abaixo são a 100% (96 DPI) e o WinForms escala o resto.
/// </remarks>
internal sealed class JanelaDoStatus : Form
{
    private readonly Label _titulo = Texto(15F, FontStyle.Regular, Visual.Noite, "Segoe UI Semibold");
    private readonly Label _mensagem = Texto(10F, FontStyle.Regular, Visual.Apoio);
    private readonly Panel _ponto = new() { Size = new Size(14, 14), Margin = new Padding(0, 10, 10, 0) };
    private readonly TableLayoutPanel _cartaoDoCodigo = Tabela(colunas: 2);
    private readonly Label _codigo = Texto(22F, FontStyle.Bold, Visual.Noite, "Consolas");
    private readonly Label _dicaDoCodigo = Texto(9.5F, FontStyle.Regular, Visual.Apoio);
    private readonly Button _copiar = Botao("Copiar", principal: false);
    private readonly Label _maquina = Valor();
    private readonly Label _identidade = Valor();
    private readonly Label _ultimoSinal = Valor();
    private readonly Label _portal = Valor();
    private readonly Label _versao = Texto(9F, FontStyle.Regular, Visual.Nevoa);
    private readonly Button _abrirPortal = Botao("Abrir o Portal", principal: false);
    private readonly Button _automacoes = Botao("Automações desta máquina", principal: true);
    private JanelaDoPortal? _janelaDoPortal;
    private StatusDoAgent _status = new();

    public JanelaDoStatus()
    {
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "Portal Biason";
        Icon = Visual.IconeDo(Sinal.Ok);
        FormBorderStyle = FormBorderStyle.FixedSingle;
        MaximizeBox = false;
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Visual.Fundo;
        Font = new Font("Segoe UI", 10F);
        ClientSize = new Size(520, 480);

        Controls.Add(Corpo());
        Controls.Add(Rodape());
        Controls.Add(Cabecalho());
        ResumeLayout(performLayout: false);
        PerformLayout();

        _copiar.Click += (_, _) => CopiarCodigo();
        _abrirPortal.Click += (_, _) => AbrirPortal(_status.Portal);
        _automacoes.Click += (_, _) => AbrirAutomacoes();
        _ponto.Paint += (_, e) =>
        {
            e.Graphics.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using var cor = new SolidBrush(Visual.CorDo(_status.SinalEm(DateTimeOffset.UtcNow)));
            e.Graphics.FillEllipse(cor, 0, 0, _ponto.Width - 1, _ponto.Height - 1);
        };
        _cartaoDoCodigo.Paint += (_, e) =>
        {
            using var borda = new Pen(Visual.Linha);
            e.Graphics.DrawRectangle(borda, 0, 0, _cartaoDoCodigo.Width - 1, _cartaoDoCodigo.Height - 1);
        };
    }

    public void Mostrar(StatusDoAgent status)
    {
        _status = status;
        DateTimeOffset agora = DateTimeOffset.UtcNow;
        Icon = Visual.IconeDo(status.SinalEm(agora));
        _titulo.Text = status.TituloEm(agora);
        _mensagem.Text = status.SemNoticia(agora)
            ? "O Agent não atualiza a situação há alguns minutos. Se continuar assim, avise quem cuida das máquinas."
            : status.Situacao == "conectado" && status.ConectadoDesde is { } desde
                ? $"Ligado ao Portal desde {desde.ToLocalTime().ToString("dd/MM 'às' HH:mm", CultureInfo.InvariantCulture)}."
                : status.Mensagem;
        _ponto.Invalidate();

        bool pendente = status.Situacao == "pendente";
        _cartaoDoCodigo.Visible = !string.IsNullOrEmpty(status.Codigo);
        _cartaoDoCodigo.BackColor = pendente ? ColorTranslator.FromHtml("#fbf6ec") : Color.White;
        _codigo.Text = status.Codigo ?? "";
        _dicaDoCodigo.Text = pendente
            ? "Quem aprova no Portal, em Máquinas, digita este código."
            : "O código desta máquina no Portal.";

        _maquina.Text = status.Maquina ?? "—";
        _identidade.Text = status.Identidade switch
        {
            "forte" => "Forte (chave no TPM)",
            "fraca" => "Fraca (chave fora do TPM)",
            _ => "—",
        };
        _ultimoSinal.Text = Quando(status.UltimoSinal, agora);
        _portal.Text = status.Portal ?? "—";
        _versao.Text = status.Versao is null ? "" : $"versão {status.Versao}";
        _abrirPortal.Enabled = Endereco(status.Portal) is not null;
        _automacoes.Enabled = Endereco(status.Portal) is not null && !string.IsNullOrEmpty(status.AgentId) && status.Situacao == "conectado";
    }

    /// <summary>A janela da máquina (ADR-033): a página do Portal para esta máquina, com o login do Portal.</summary>
    public void AbrirAutomacoes()
    {
        if (Endereco(_status.Portal) is not { } portal || string.IsNullOrEmpty(_status.AgentId))
        {
            return;
        }

        if (_janelaDoPortal is { IsDisposed: false })
        {
            _janelaDoPortal.Activate();
            return;
        }

        _janelaDoPortal = new JanelaDoPortal(portal, _status.AgentId);
        _janelaDoPortal.Show();
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        if (e.CloseReason == CloseReason.UserClosing)
        {
            e.Cancel = true;
            Hide();
            return;
        }

        base.OnFormClosing(e);
    }

    public void CopiarCodigo()
    {
        if (string.IsNullOrEmpty(_status.Codigo))
        {
            return;
        }

        try
        {
            Clipboard.SetText(_status.Codigo);
        }
        catch (System.Runtime.InteropServices.ExternalException)
        {
            // Outro programa está com a área de transferência aberta: tenta de novo no próximo clique.
            return;
        }

        _copiar.Text = "Copiado";
        var volta = new System.Windows.Forms.Timer { Interval = 1500 };
        volta.Tick += (_, _) =>
        {
            _copiar.Text = "Copiar";
            volta.Dispose();
        };
        volta.Start();
    }

    /// <summary>Abre o Portal no navegador. Só endereço https (é o que o núcleo usa).</summary>
    public static void AbrirPortal(string? portal)
    {
        if (Endereco(portal) is { } url)
        {
            Process.Start(new ProcessStartInfo(url.ToString()) { UseShellExecute = true });
        }
    }

    private static Uri? Endereco(string? portal) =>
        Uri.TryCreate(portal, UriKind.Absolute, out Uri? url) && url.Scheme == Uri.UriSchemeHttps ? url : null;

    private static string Quando(DateTimeOffset? hora, DateTimeOffset agora)
    {
        if (hora is not { } quando)
        {
            return "—";
        }

        TimeSpan passou = agora - quando;
        string local = quando.ToLocalTime().ToString("HH:mm:ss", CultureInfo.InvariantCulture);
        if (passou < TimeSpan.FromMinutes(1))
        {
            return $"há {Math.Max(0, (int)passou.TotalSeconds)} s ({local})";
        }

        return passou < TimeSpan.FromHours(1)
            ? $"há {(int)passou.TotalMinutes} min ({local})"
            : quando.ToLocalTime().ToString("dd/MM HH:mm", CultureInfo.InvariantCulture);
    }

    private Control Cabecalho()
    {
        TableLayoutPanel faixa = Tabela(colunas: 2);
        faixa.Dock = DockStyle.Top;
        faixa.BackColor = Visual.Noite;
        faixa.Padding = new Padding(20, 10, 20, 10);
        var marca = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        marca.Controls.Add(Texto(17F, FontStyle.Bold, Color.White, texto: "PORTAL BIASON"));
        marca.Controls.Add(Texto(8F, FontStyle.Regular, Visual.Nevoa, texto: "O AGENT DESTA MÁQUINA · PORTAL DE AUTOMAÇÕES"));
        faixa.Controls.Add(marca, 0, 0);
        _versao.Anchor = AnchorStyles.Right;
        faixa.Controls.Add(_versao, 1, 0);
        return faixa;
    }

    private Control Corpo()
    {
        TableLayoutPanel corpo = Tabela(colunas: 1);
        corpo.Dock = DockStyle.Fill;
        corpo.AutoSize = false;
        corpo.Padding = new Padding(22, 16, 22, 8);

        var linhaDoTitulo = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 4) };
        linhaDoTitulo.Controls.AddRange([_ponto, _titulo]);
        corpo.Controls.Add(linhaDoTitulo);
        _mensagem.Margin = new Padding(0, 0, 0, 12);
        corpo.Controls.Add(Largo(_mensagem));

        // O cartão do código: código e dica à esquerda, Copiar à direita.
        _cartaoDoCodigo.Padding = new Padding(16, 10, 16, 10);
        _cartaoDoCodigo.Margin = new Padding(0, 0, 0, 12);
        var textos = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        textos.Controls.Add(Texto(9.5F, FontStyle.Regular, Visual.Apoio, texto: "Código de conferência"));
        textos.Controls.Add(_codigo);
        textos.Controls.Add(_dicaDoCodigo);
        _cartaoDoCodigo.Controls.Add(textos, 0, 0);
        _copiar.Anchor = AnchorStyles.Right;
        _cartaoDoCodigo.Controls.Add(_copiar, 1, 0);
        corpo.Controls.Add(Largo(_cartaoDoCodigo));

        TableLayoutPanel detalhes = Tabela(colunas: 2);
        detalhes.ColumnStyles[0] = new ColumnStyle(SizeType.Absolute, 120);
        detalhes.ColumnStyles[1] = new ColumnStyle(SizeType.Percent, 100);
        Linha(detalhes, "Máquina", _maquina);
        Linha(detalhes, "Identidade", _identidade);
        Linha(detalhes, "Último sinal", _ultimoSinal);
        Linha(detalhes, "Portal", _portal);
        corpo.Controls.Add(Largo(detalhes));
        return corpo;
    }

    private Control Rodape()
    {
        var rodape = new FlowLayoutPanel
        {
            Dock = DockStyle.Bottom,
            AutoSize = true,
            FlowDirection = FlowDirection.RightToLeft,
            Padding = new Padding(16, 14, 16, 14),
            BackColor = Color.White,
        };
        Button fechar = Botao("Fechar", principal: false);
        fechar.Click += (_, _) => Hide();
        rodape.Controls.AddRange([fechar, _abrirPortal, _automacoes]);
        return rodape;
    }

    private static void Linha(TableLayoutPanel tabela, string rotulo, Label valor)
    {
        Label nome = Texto(10F, FontStyle.Regular, Visual.Apoio, texto: rotulo);
        nome.Margin = valor.Margin = new Padding(0, 4, 0, 4);
        tabela.Controls.Add(nome);
        tabela.Controls.Add(Largo(valor));
    }

    /// <summary>Uma tabela que cresce com o conteúdo; a última coluna ocupa o que sobra.</summary>
    private static TableLayoutPanel Tabela(int colunas)
    {
        var tabela = new TableLayoutPanel
        {
            ColumnCount = colunas,
            AutoSize = true,
            AutoSizeMode = AutoSizeMode.GrowAndShrink,
            Margin = Padding.Empty,
        };
        for (int i = 0; i < colunas; i++)
        {
            tabela.ColumnStyles.Add(i == colunas - 1 && colunas > 1
                ? new ColumnStyle(SizeType.AutoSize)
                : new ColumnStyle(SizeType.Percent, 100));
        }

        return tabela;
    }

    /// <summary>Estica na largura da coluna (o texto quebra ali, em vez de sair da janela).</summary>
    private static T Largo<T>(T controle)
        where T : Control
    {
        controle.Anchor = AnchorStyles.Left | AnchorStyles.Right | AnchorStyles.Top;
        return controle;
    }

    private static Label Texto(float tamanho, FontStyle estilo, Color cor, string familia = "Segoe UI", string texto = "") =>
        new() { Text = texto, AutoSize = true, Font = new Font(familia, tamanho, estilo), ForeColor = cor, Margin = Padding.Empty };

    private static Label Valor() => Texto(10F, FontStyle.Regular, Visual.Texto);

    private static Button Botao(string texto, bool principal)
    {
        var botao = new Button
        {
            Text = texto,
            AutoSize = true,
            MinimumSize = new Size(110, 34),
            FlatStyle = FlatStyle.Flat,
            BackColor = principal ? Visual.Marinho : Color.White,
            ForeColor = principal ? Color.White : Visual.Noite,
            Cursor = Cursors.Hand,
            Margin = new Padding(8, 0, 0, 0),
        };
        botao.FlatAppearance.BorderColor = principal ? Visual.Marinho : Visual.Linha;
        return botao;
    }
}
