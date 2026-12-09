using System.Globalization;
using System.ServiceProcess;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela abre o console instalado e usa o cartão nativo para recuperação sem WebView2.
/// Fechar só esconde: o ícone continua na bandeja.
/// </summary>
/// <remarks>Tudo em tabelas que se ajustam: o Windows muda a escala por monitor e a janela acompanha.</remarks>
internal sealed class AreaDeTrabalho : Form
{
    private readonly Panel _pontoDaFaixa = new() { Size = new Size(10, 10), Margin = new Padding(0, 9, 8, 0) };
    private readonly Label _maquinaNaFaixa = Texto(10.5F, FontStyle.Bold, Color.White, "Segoe UI Semibold");
    private readonly Label _situacaoNaFaixa = Texto(9.5F, FontStyle.Regular, Visual.Nevoa);
    private readonly Label _codigoNaFaixa = Texto(10.5F, FontStyle.Bold, Color.White, "Consolas");
    private readonly Button _copiarNaFaixa = BotaoDaFaixa("Copiar");
    private readonly Label _versao = Texto(8.5F, FontStyle.Regular, Visual.Nevoa);

    private readonly Panel _conteudo = new() { Dock = DockStyle.Fill, BackColor = Visual.Fundo };
    private readonly Control _situacao;
    private readonly Label _titulo = Texto(16F, FontStyle.Regular, Visual.Noite, "Segoe UI Semibold");
    private readonly Label _mensagem = Texto(10.5F, FontStyle.Regular, Visual.Apoio);
    private readonly Panel _ponto = new() { Size = new Size(14, 14), Margin = new Padding(0, 11, 10, 0) };
    private readonly TableLayoutPanel _cartaoDoCodigo = Tabela(colunas: 2);
    private readonly Label _codigo = Texto(24F, FontStyle.Bold, Visual.Noite, "Consolas");
    private readonly Label _dicaDoCodigo = Texto(9.5F, FontStyle.Regular, Visual.Apoio);
    private readonly Button _copiar = Botao("Copiar", principal: false);
    private readonly Label _maquina = Valor();
    private readonly Label _identidade = Valor();
    private readonly Label _ultimoSinal = Valor();
    private readonly Label _portal = Valor();

    private readonly PastasLocais _pastas = new();
    private readonly RodadasLocais _rodadas = new();
    private readonly ConexaoComONucleo _nucleo;
    private readonly AcessoDoConsole _acesso = new();
    private ConsoleLocal? _console;
    private readonly Control _faixa;
    private bool _assinando;

    private StatusDoAgent _status = new();

    public AreaDeTrabalho()
    {
        _nucleo = new ConexaoComONucleo(_rodadas);
        SuspendLayout();
        AutoScaleDimensions = new SizeF(96F, 96F);
        AutoScaleMode = AutoScaleMode.Dpi;
        Text = "Portal Biason";
        Icon = Visual.IconeDo(Sinal.Ok);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Visual.Fundo;
        Font = new Font("Segoe UI", 10F);
        ClientSize = new Size(1040, 680);
        MinimumSize = new Size(480, 400);

        _situacao = Situacao();
        _conteudo.Controls.Add(_situacao);
        Controls.Add(_conteudo);
        _faixa = Faixa();
        Controls.Add(_faixa);
        ResumeLayout(performLayout: false);
        PerformLayout();

        _copiar.Click += (_, _) => CopiarCodigo(_copiar);
        _copiarNaFaixa.Click += (_, _) => CopiarCodigo(_copiarNaFaixa);
        PintarPonto(_ponto);
        PintarPonto(_pontoDaFaixa);
        _cartaoDoCodigo.Paint += (_, e) =>
        {
            using var borda = new Pen(Visual.Linha);
            e.Graphics.DrawRectangle(borda, 0, 0, _cartaoDoCodigo.Width - 1, _cartaoDoCodigo.Height - 1);
        };
    }

    protected override async void OnShown(EventArgs e)
    {
        base.OnShown(e);
        if (new[] { "index.html", "console.js", "console.css" }.Any(arquivo => !File.Exists(Path.Combine(ConsoleLocal.Pasta, arquivo))))
        {
            return;
        }

        var console = new ConsoleLocal { Dock = DockStyle.Fill };
        _console = console;
        _conteudo.Controls.Add(console);
        if (await console.AbrirAsync(AtenderConsole, ConsultarConsoleAsync) && !IsDisposed)
        {
            MostrarConsole();
        }
        else if (!IsDisposed)
        {
            _console = null;
            console.Dispose();
        }
    }

    private void MostrarConsole()
    {
        Text = "Portal Biason";
        _faixa.Visible = _situacao.Visible = false;
        if (_console is not null)
        {
            _console.Visible = true;
            _console.BringToFront();
            _console.Focus();
        }
        EnviarEstadoDoConsole();
    }

    private void AtenderConsole(string pedido)
    {
        switch (pedido)
        {
            case "estado": EnviarEstadoDoConsole(); break;
            case "copiar_codigo": CopiarCodigo(_copiar); break;
        }
    }

    private async Task<JsonObject> ConsultarConsoleAsync(JsonObject pedido)
    {
        string? agentId = _status.AgentId;
        var acao = (string?)pedido["acao"];
        if (acao == "catalogo")
        {
            var catalogo = await _nucleo.LerAsync(pedido);
            if (!string.IsNullOrEmpty(agentId) && catalogo["estado"]?.GetValue<string>() == "ok")
            {
                catalogo["pastas"] = _pastas.Listar(agentId);
            }
            return catalogo;
        }
        if (acao == "recadastrar")
        {
            // Revogado ou recusado: o núcleo confere a situação, troca a chave e pede outro cadastro ao Portal.
            return await _nucleo.LerAsync(new JsonObject { ["acao"] = "recadastrar" });
        }
        if (string.IsNullOrEmpty(agentId))
        {
            return new JsonObject { ["estado"] = "indisponivel" };
        }
        if (acao is "entrar" or "codigo" or "sair" or "opcoes" or "windows")
        {
            return await _acesso.AtenderAsync(Endereco(_status.Portal), agentId, pedido, Handle, _nucleo.LerAsync);
        }
        if (acao == "listar" && _status.Situacao == "conectado")
        {
            _ = _acesso.RenovarAsync(Endereco(_status.Portal), agentId, _nucleo.LerAsync);
        }
        if (acao == "assinar_versao")
        {
            return await AssinarVersaoAsync(agentId, pedido);
        }
        if (acao is "catalogo_portal" or "historico_portal" or "formulario" or "itens" or "executar" or "versoes_para_assinar")
        {
            return await _acesso.ConsultarPortalAsync(Endereco(_status.Portal), agentId, pedido, _nucleo.LerAsync,
                id => ConfirmarPastaAsync(agentId, id));
        }
        return await _nucleo.LerAsync(pedido);
    }

    /// <summary>
    /// "Assinar versões": a página manda só o id da versão. A janela confere a situação das chaves, pede o manifesto ao
    /// Portal, confere-o, mostra o que vai assinar numa caixa do Windows e, com o Sim, pede a senha na caixa dela,
    /// assina aqui e devolve o envelope ao Portal. O Portal nunca assina. Uma assinatura por vez.
    /// </summary>
    private async Task<JsonObject> AssinarVersaoAsync(string agentId, JsonObject pedido)
    {
        if (pedido["versao_id"] is not JsonValue valor || !valor.TryGetValue(out long versaoId) || versaoId <= 0)
        {
            return new JsonObject { ["estado"] = "indisponivel" };
        }

        if (_assinando)
        {
            return new JsonObject { ["estado"] = "indisponivel", ["mensagem"] = "Já há uma assinatura em andamento nesta janela." };
        }

        _assinando = true;
        try
        {
            Uri? portal = Endereco(_status.Portal);
            var assinar = new AssinarVersao(
                (rota, corpo) => _acesso.JanelaAsync(portal, agentId, rota, corpo, _nucleo.LerAsync),
                texto => !IsDisposed && MessageBox.Show(this, texto, "Portal Biason · assinar versão", MessageBoxButtons.YesNo,
                    MessageBoxIcon.Question, MessageBoxDefaultButton.Button2) == DialogResult.Yes,
                senha => IsDisposed ? null : CaixaDaSenha.Pedir(this, senha.Titulo, senha.Texto, senha.Criar, senha.Aviso));
            return await assinar.AssinarAsync(versaoId);
        }
        finally
        {
            _assinando = false;
        }
    }

    private async Task<bool> ConfirmarPastaAsync(string agentId, long automacao)
    {
        string caminho = _pastas.Caminho(agentId, automacao)
            ?? throw new InvalidOperationException("A pasta desta automação não está vinculada à sua conta do Windows.");
        var comando = RodadasLocais.Montar(caminho);
        if (MessageBox.Show(_console ?? (IWin32Window)this,
            $"Rodar o código desta pasta na sua conta do Windows?\n\nPasta: {caminho}\nComando: {comando.Descricao}\n\n"
            + "Confirme somente se você conhece o código desta pasta.",
            "Portal Biason · rodar pasta local", MessageBoxButtons.YesNo, MessageBoxIcon.Warning,
            MessageBoxDefaultButton.Button2) != DialogResult.Yes)
            return false;
        string id = automacao.ToString(CultureInfo.InvariantCulture);
        _rodadas.Guardar(id, comando);
        await _nucleo.ConfirmarAsync(id);
        return true;
    }

    private void EnviarEstadoDoConsole()
    {
        if (_console?.CoreWebView2 is null)
        {
            return;
        }

        var agora = DateTimeOffset.UtcNow;
        string agente = "Sem resposta do Agent";
        bool temStatus = _status.Existe && _status.AtualizadoEm is not null && !_status.SemNoticia(agora);
        string portal = temStatus ? _status.Situacao switch
        {
            "sem_conexao" => "Portal indisponível",
            "parado" or "iniciando" or "atualizando" => "Conexão com o Portal desconhecida",
            _ => _status.TituloEm(agora),
        } : "Conexão com o Portal desconhecida";

        using var servico = new ServiceController("PortalBiason");
        try
        {
            var estadoDoServico = servico.Status;
            agente = estadoDoServico switch
            {
                ServiceControllerStatus.Stopped => "Agent parado",
                ServiceControllerStatus.StartPending => "Agent iniciando",
                ServiceControllerStatus.StopPending => "Agent parando",
                ServiceControllerStatus.Running when temStatus && _status.Situacao != "parado" => "Agent em execução",
                _ => agente,
            };
            if (estadoDoServico == ServiceControllerStatus.Stopped)
            {
                portal = "Conexão com o Portal desconhecida";
            }
        }
        catch (InvalidOperationException ex) when (ex.InnerException is System.ComponentModel.Win32Exception)
        {
            if (temStatus && _status.Situacao == "parado")
            {
                agente = "Agent parado";
            }
        }

        _console.EnviarEstado(new
        {
            maquina = _status.Maquina ?? Environment.MachineName,
            agente,
            portal,
            mensagem = temStatus && agente != "Agent parado" ? _status.Mensagem : "",
            // Revogado ou recusado: o console oferece "Pedir cadastro de novo".
            situacao = temStatus ? _status.Situacao : null,
            codigo = _status.Codigo,
            versao = _status.Versao,
            identidade = _identidade.Text,
            ultimoSinal = _status.UltimoSinal,
            portalConfigurado = Endereco(_status.Portal)?.GetLeftPart(UriPartial.Authority),
        });
    }

    /// <summary>Atualiza o estado do console e dos controles nativos.</summary>
    public void Mostrar(StatusDoAgent status)
    {
        _status = status;
        DateTimeOffset agora = DateTimeOffset.UtcNow;
        Sinal sinal = status.SinalEm(agora);
        Icon = Visual.IconeDo(sinal);
        string titulo = status.TituloEm(agora);

        _maquinaNaFaixa.Text = status.Maquina ?? "Esta máquina";
        _situacaoNaFaixa.Text = titulo;
        _codigoNaFaixa.Text = status.Codigo ?? "";
        _copiarNaFaixa.Visible = _codigoNaFaixa.Visible = !string.IsNullOrEmpty(status.Codigo);
        _versao.Text = status.Versao is null ? "" : $"v{status.Versao}";
        _pontoDaFaixa.Invalidate();

        _titulo.Text = titulo;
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
        _dicaDoCodigo.Text = pendente ? "Quem aprova no Portal, em Máquinas, digita este código." : "O código desta máquina no Portal.";
        _maquina.Text = status.Maquina ?? "—";
        _identidade.Text = status.Identidade switch
        {
            "forte" => "Forte (chave no TPM)",
            "fraca" => "Fraca (chave fora do TPM)",
            _ => "—",
        };
        _ultimoSinal.Text = Quando(status.UltimoSinal, agora);
        _portal.Text = status.Portal ?? "—";

        // A pasta assinada continua disponível para pedidos do núcleo antes de abrir a janela online.
        if (status.AgentId is { Length: > 0 } agentId)
        {
            _rodadas.PastaDe = id => long.TryParse(id, out long n) ? _pastas.Caminho(agentId, n) : null;
        }

        EnviarEstadoDoConsole();
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            // A janela fechou de vez (o ícone saiu): o que ela lançou cai junto.
            _rodadas.Dispose();
            _nucleo.Dispose();
        }

        base.Dispose(disposing);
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

    public void CopiarCodigo(Button? quem = null)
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
            return; // outro programa está com a área de transferência: tenta de novo no próximo clique
        }

        if (quem is null)
        {
            return;
        }

        string antes = quem.Text;
        quem.Text = "Copiado";
        var volta = new System.Windows.Forms.Timer { Interval = 1500 };
        volta.Tick += (_, _) =>
        {
            quem.Text = antes;
            volta.Dispose();
        };
        volta.Start();
    }

    private static Uri? Endereco(string? portal) =>
        Uri.TryCreate(portal, UriKind.Absolute, out Uri? url) && url.Scheme == Uri.UriSchemeHttps ? url : null;

    private void PintarPonto(Panel ponto)
    {
        ponto.Paint += (_, e) =>
        {
            e.Graphics.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
            using var cor = new SolidBrush(Visual.CorDo(_status.SinalEm(DateTimeOffset.UtcNow)));
            e.Graphics.FillEllipse(cor, 0, 0, ponto.Width - 1, ponto.Height - 1);
        };
    }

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

    /// <summary>A faixa de cima: o "P" e a máquina à esquerda; o código e a versão à direita.</summary>
    private Control Faixa()
    {
        TableLayoutPanel faixa = Tabela(colunas: 2);
        faixa.Dock = DockStyle.Top;
        faixa.BackColor = Visual.Noite;
        faixa.Padding = new Padding(14, 8, 14, 8);
        faixa.ColumnStyles[0] = new ColumnStyle(SizeType.Percent, 100);
        faixa.ColumnStyles[1] = new ColumnStyle(SizeType.AutoSize);

        var esquerda = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        var logo = new PictureBox
        {
            Size = new Size(34, 34),
            SizeMode = PictureBoxSizeMode.Zoom,
            Image = Visual.Marca(),
            Margin = new Padding(0, 2, 12, 0),
        };
        var nomes = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        var linhaDaMaquina = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        linhaDaMaquina.Controls.Add(Texto(10.5F, FontStyle.Bold, Visual.Nevoa, texto: "PORTAL BIASON  ·  "));
        linhaDaMaquina.Controls.Add(_maquinaNaFaixa);
        var linhaDaSituacao = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = Padding.Empty };
        _pontoDaFaixa.Margin = new Padding(0, 5, 6, 0);
        linhaDaSituacao.Controls.AddRange([_pontoDaFaixa, _situacaoNaFaixa]);
        nomes.Controls.AddRange([linhaDaMaquina, linhaDaSituacao]);
        esquerda.Controls.AddRange([logo, nomes]);
        faixa.Controls.Add(esquerda, 0, 0);

        var direita = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = Padding.Empty, Anchor = AnchorStyles.Right };
        var codigo = new FlowLayoutPanel { FlowDirection = FlowDirection.TopDown, AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 8, 0) };
        codigo.Controls.Add(Texto(8F, FontStyle.Regular, Visual.Nevoa, texto: "CÓDIGO DESTA MÁQUINA"));
        codigo.Controls.Add(_codigoNaFaixa);
        _versao.Margin = new Padding(12, 8, 0, 0);
        direita.Controls.AddRange([codigo, _copiarNaFaixa, _versao]);
        faixa.Controls.Add(direita, 1, 0);
        return faixa;
    }

    /// <summary>A situação completa (sem a página do Portal): no meio da janela, como um cartão.</summary>
    private Control Situacao()
    {
        var fundo = new TableLayoutPanel { Dock = DockStyle.Fill, ColumnCount = 3, RowCount = 1, BackColor = Visual.Fundo };
        fundo.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));
        fundo.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute, 560));
        fundo.ColumnStyles.Add(new ColumnStyle(SizeType.Percent, 50));

        TableLayoutPanel corpo = Tabela(colunas: 1);
        corpo.Dock = DockStyle.Top;
        corpo.Padding = new Padding(8, 36, 8, 8);
        var linhaDoTitulo = new FlowLayoutPanel { AutoSize = true, WrapContents = false, Margin = new Padding(0, 0, 0, 4) };
        linhaDoTitulo.Controls.AddRange([_ponto, _titulo]);
        corpo.Controls.Add(linhaDoTitulo);
        _mensagem.Margin = new Padding(0, 0, 0, 16);
        corpo.Controls.Add(Largo(_mensagem));

        _cartaoDoCodigo.Padding = new Padding(16, 12, 16, 12);
        _cartaoDoCodigo.Margin = new Padding(0, 0, 0, 16);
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
        detalhes.Margin = new Padding(0, 0, 0, 16);
        corpo.Controls.Add(Largo(detalhes));

        fundo.Controls.Add(corpo, 1, 0);
        return fundo;
    }

    private static void Linha(TableLayoutPanel tabela, string rotulo, Label valor)
    {
        Label nome = Texto(10F, FontStyle.Regular, Visual.Apoio, texto: rotulo);
        nome.Margin = valor.Margin = new Padding(0, 4, 0, 4);
        tabela.Controls.Add(nome);
        tabela.Controls.Add(Largo(valor));
    }

    private static TableLayoutPanel Tabela(int colunas)
    {
        var tabela = new TableLayoutPanel { ColumnCount = colunas, AutoSize = true, AutoSizeMode = AutoSizeMode.GrowAndShrink, Margin = Padding.Empty };
        for (int i = 0; i < colunas; i++)
        {
            tabela.ColumnStyles.Add(i == colunas - 1 && colunas > 1 ? new ColumnStyle(SizeType.AutoSize) : new ColumnStyle(SizeType.Percent, 100));
        }

        return tabela;
    }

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
            Margin = Padding.Empty,
        };
        botao.FlatAppearance.BorderColor = principal ? Visual.Marinho : Visual.Linha;
        return botao;
    }

    private static Button BotaoDaFaixa(string texto)
    {
        var botao = new Button
        {
            Text = texto,
            AutoSize = true,
            MinimumSize = new Size(72, 28),
            FlatStyle = FlatStyle.Flat,
            BackColor = Visual.Noite,
            ForeColor = Color.White,
            Cursor = Cursors.Hand,
            Margin = new Padding(0, 6, 0, 0),
            Font = new Font("Segoe UI", 9F),
        };
        botao.FlatAppearance.BorderColor = Visual.Marinho;
        botao.FlatAppearance.MouseOverBackColor = Visual.Marinho;
        return botao;
    }
}
