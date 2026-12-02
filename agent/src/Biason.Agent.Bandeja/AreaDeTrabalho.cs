using System.Diagnostics;
using System.Globalization;
using System.Text.Json.Nodes;

namespace Biason.Agent.Bandeja;

/// <summary>
/// A janela do Portal Biason (Fase 5b): uma área de trabalho só.
/// <list type="bullet">
/// <item>Em cima, a faixa nativa: o "P", a máquina, a situação (com a cor), o código de conferência com Copiar e a
/// versão. Vem do <c>status.json</c> e funciona mesmo sem o Portal.</item>
/// <item>Embaixo, com a máquina aprovada e conectada, a página do Portal desta máquina (<see cref="PaginaDoPortal"/>): a
/// lista das automações à esquerda e o detalhe à direita, com o login do Portal.</item>
/// <item>Sem isso (pendente, sem conexão, revogada, parada), a situação completa: o que está acontecendo, o código em
/// destaque quando falta aprovar, a máquina, a identidade, o último sinal e o Portal.</item>
/// </list>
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
    private readonly Button _abrirPortal = Botao("Abrir o Portal no navegador", principal: false);

    private readonly PastasLocais _pastas = new();
    private readonly RodadasLocais _rodadas = new();
    private readonly ConexaoComONucleo _nucleo;
    private PaginaDoPortal? _pagina;

    // A chave de conteúdo que a senha acabou de abrir na configuração (ADR-043): vale para a assinatura que vem logo em
    // seguida, uma vez e por pouco tempo, para a pessoa não digitar a senha duas vezes.
    private System.Security.Cryptography.ECDsa? _chaveAberta;
    private DateTime _chaveAbertaAte;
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
        MinimumSize = new Size(640, 480);

        _situacao = Situacao();
        _conteudo.Controls.Add(_situacao);
        Controls.Add(_conteudo);
        Controls.Add(Faixa());
        ResumeLayout(performLayout: false);
        PerformLayout();

        _copiar.Click += (_, _) => CopiarCodigo(_copiar);
        _copiarNaFaixa.Click += (_, _) => CopiarCodigo(_copiarNaFaixa);
        _abrirPortal.Click += (_, _) => AbrirPortal(_status.Portal);
        PintarPonto(_ponto);
        PintarPonto(_pontoDaFaixa);
        _cartaoDoCodigo.Paint += (_, e) =>
        {
            using var borda = new Pen(Visual.Linha);
            e.Graphics.DrawRectangle(borda, 0, 0, _cartaoDoCodigo.Width - 1, _cartaoDoCodigo.Height - 1);
        };
    }

    /// <summary>A situação mais recente: a faixa sempre; embaixo, a página do Portal quando dá, senão a situação completa.</summary>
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
        _abrirPortal.Enabled = Endereco(status.Portal) is not null;

        // A página do Portal abre uma vez, com a máquina conectada; depois fica (ela mesma diz se o Portal sumir).
        if (_pagina is null && status.Situacao == "conectado" && Endereco(status.Portal) is { } portal && !string.IsNullOrEmpty(status.AgentId))
        {
            _pagina = new PaginaDoPortal();
            _pagina.TituloMudou += t => Text = string.IsNullOrEmpty(t) ? "Portal Biason" : $"Portal Biason · {t}";
            string agentId = status.AgentId;
            _pagina.Pedidos = (pedido, dados) => AtenderAsync(agentId, pedido, dados);
            // Pasta assinada (Fase 5c): o núcleo pede para rodar pelo id da automação; a pasta é a ligada nesta conta.
            _rodadas.PastaDe = id => long.TryParse(id, out long n) ? _pastas.Caminho(agentId, n) : null;
            _conteudo.Controls.Add(_pagina);
            _pagina.BringToFront();
            _ = _pagina.AbrirAsync(portal, status.AgentId);
        }

        _situacao.Visible = _pagina is null;
    }

    /// <summary>
    /// O catálogo fechado de pedidos da página (Fase 5b): as pastas locais. Escolher e ler a pasta, ligar e desligar da
    /// automação do Portal, abrir no Explorador; e o Rodar, que só vale depois que a pessoa confirma na caixa do Windows
    /// (a página não consegue confirmar sozinha).
    /// </summary>
    private Task<JsonNode?> AtenderAsync(string agentId, string pedido, JsonObject dados)
    {
        long Automacao() => dados["automation_id"]?.GetValue<long>() ?? throw new ArgumentException("automation_id faltando");
        if (pedido == "rodar_pasta")
        {
            return RodarPastaAsync(agentId, Automacao(), dados["nome"]?.GetValue<string>(), dados["terminal"]?.GetValue<bool>() == true);
        }

        if (pedido == "assinar_pasta")
        {
            return Task.FromResult(AssinarPasta(agentId, Automacao(), dados));
        }

        if (pedido == "preparar_assinatura")
        {
            return Task.FromResult(PrepararAssinatura(dados));
        }

        if (pedido == "login_microsoft")
        {
            return EntrarComMicrosoftAsync(dados);
        }

        JsonNode? resposta = pedido switch
        {
            "casca" => new JsonObject { ["versao"] = Application.ProductVersion.Split('+')[0], ["recursos"] = new JsonArray("pastas", "rodar", "publicar", "login_microsoft", "assinar", "preparar_assinatura") },
            "pastas" => _pastas.Listar(agentId),
            "escolher_pasta" => _pastas.Escolher(this) is { } lida
                ? new JsonObject { ["selecao"] = lida.Selecao, ["nome"] = lida.Nome, ["manifesto"] = lida.Manifesto }
                : null,
            "lembrar_pasta" => Feito(() => _pastas.Lembrar(agentId, dados["selecao"]?.GetValue<string>() ?? "", Automacao())),
            "esquecer_pasta" => Feito(() => _pastas.Esquecer(agentId, Automacao())),
            // ADR-044: a janela fica conectada (o lembrete do Portal, cifrado pela conta do Windows).
            "lembrar_sessao" => Feito(() => SessaoLembrada.Guardar(agentId, dados["lembrete"]?.GetValue<string>() ?? "")),
            "sessao_lembrada" => SessaoLembrada.Ler(agentId) is { } lembrete ? new JsonObject { ["lembrete"] = lembrete } : null,
            "esquecer_sessao" => Feito(() => SessaoLembrada.Esquecer(agentId)),
            "abrir_pasta" => Feito(() => _pastas.Abrir(agentId, Automacao())),
            "ler_pasta" => _pastas.Caminho(agentId, Automacao()) is { } caminho
                ? new JsonObject { ["nome"] = new DirectoryInfo(caminho).Name, ["manifesto"] = PastasLocais.LerManifesto(caminho) }
                : throw new InvalidOperationException("Esta pasta não está ligada nesta conta: aponte de novo."),
            "arquivos_da_pasta" => _pastas.Caminho(agentId, Automacao()) is { } daPasta
                ? ArquivosDaPasta(daPasta)
                : throw new InvalidOperationException("Esta pasta não está ligada nesta conta: aponte de novo."),
            "empacotar_pasta" => _pastas.Caminho(agentId, Automacao()) is { } pasta
                ? Empacotada(pasta)
                : throw new InvalidOperationException("Esta pasta não está ligada nesta conta: aponte de novo."),
            _ => throw new InvalidOperationException($"pedido desconhecido: {(pedido.Length > 40 ? pedido[..40] : pedido)}"),
        };
        return Task.FromResult(resposta);
    }

    /// <summary>
    /// O Rodar de uma pasta local: a pessoa vê a pasta e o comando e confirma; só então o núcleo aceita a execução que a
    /// página vai pedir ao Portal (uma vez, por pouco tempo). <c>null</c>: a pessoa não confirmou.
    /// </summary>
    private async Task<JsonNode?> RodarPastaAsync(string agentId, long automationId, string? nome, bool terminal)
    {
        string caminho = _pastas.Caminho(agentId, automationId) ?? throw new InvalidOperationException("Esta pasta não está ligada nesta conta: aponte de novo.");
        RodadasLocais.ComandoLocal comando = RodadasLocais.Montar(caminho) with { Terminal = terminal };
        string titulo = string.IsNullOrWhiteSpace(nome) ? new DirectoryInfo(caminho).Name : nome.Length > 120 ? nome[..120] : nome;
        DialogResult escolha = MessageBox.Show(
            this,
            $"Rodar {titulo} agora, nesta máquina{(terminal ? ", num terminal" : "")}?\n\nPasta: {caminho}\nComando: {comando.Descricao}\n\n"
            + "O código desta pasta não é assinado: ele roda na sua conta do Windows, como está agora. Confirme só se você conhece este código.",
            "Portal Biason · rodar pasta local",
            MessageBoxButtons.YesNo,
            MessageBoxIcon.Warning,
            MessageBoxDefaultButton.Button2);
        if (escolha != DialogResult.Yes)
        {
            return null;
        }

        string id = automationId.ToString(System.Globalization.CultureInfo.InvariantCulture);
        _rodadas.Guardar(id, comando);
        await _nucleo.ConfirmarAsync(id);
        return new JsonObject { ["confirmado"] = true, ["comando"] = comando.Descricao };
    }

    /// <summary>
    /// Entrar com a Microsoft (Fase 5c): <c>{modo: "windows"|"navegador", tenant, client_id}</c> → <c>{id_token}</c>, ou
    /// <c>null</c> se a pessoa cancelou. O <c>id_token</c> vai só para a página do Portal, que o entrega ao Portal.
    /// </summary>
    private async Task<JsonNode?> EntrarComMicrosoftAsync(JsonObject dados)
    {
        string tenant = dados["tenant"]?.GetValue<string>() ?? "";
        string clientId = dados["client_id"]?.GetValue<string>() ?? "";
        bool windows = dados["modo"]?.GetValue<string>() != "navegador";
        using var prazo = new CancellationTokenSource(TimeSpan.FromMinutes(5));
        string? idToken = await EntrarComMicrosoft.EntrarAsync(tenant, clientId, windows, Handle, prazo.Token);
        Activate();
        return idToken is null ? null : new JsonObject { ["id_token"] = idToken };
    }

    protected override void Dispose(bool disposing)
    {
        if (disposing)
        {
            // A janela fechou de vez (o ícone saiu): o que ela lançou cai junto.
            _rodadas.Dispose();
            _nucleo.Dispose();
            _chaveAberta?.Dispose();
        }

        base.Dispose(disposing);
    }

    /// <summary>"Assinar esta pasta" (Fase 5c), 1: o que a pasta tem agora (cada arquivo) e o automation.yaml.</summary>
    private static JsonObject ArquivosDaPasta(string pasta)
    {
        var arquivos = new JsonArray();
        foreach (PastasLocais.ArquivoDaPasta a in PastasLocais.ListarArquivos(pasta))
        {
            arquivos.Add(new JsonObject { ["caminho"] = a.Caminho, ["sha256"] = a.Sha256, ["tamanho"] = a.Tamanho });
        }

        return new JsonObject { ["arquivos"] = arquivos, ["manifesto"] = PastasLocais.LerManifesto(pasta) };
    }

    /// <summary>
    /// "Assinar esta pasta" (Fase 5c), 2: confere que o manifesto do pedido é desta pasta agora e da entrada do
    /// automation.yaml; mostra o que vai assinar e pede a senha da chave (cria a chave na primeira vez, com senha forte).
    /// Devolve o envelope assinado, ou <c>null</c> se a pessoa cancelou.
    /// </summary>
    private JsonNode? AssinarPasta(string agentId, long automationId, JsonObject dados)
    {
        string pasta = _pastas.Caminho(agentId, automationId) ?? throw new InvalidOperationException("Esta pasta não está ligada nesta conta: aponte de novo.");
        JsonObject manifesto = dados["manifesto"] as JsonObject ?? throw new InvalidOperationException("O Portal não mandou o manifesto.");
        AssinaturaDaPasta.ConferirComAPasta(manifesto, pasta);
        string hash = AssinaturaDaPasta.HashDoManifesto(manifesto);
        if (dados["hash_do_manifesto"]?.GetValue<string>() is { } doPortal && !string.Equals(doPortal, hash, StringComparison.OrdinalIgnoreCase))
        {
            throw new InvalidOperationException("O hash do manifesto não confere com o que o Portal mostrou.");
        }

        var declaradas = (dados["chaves_declaradas"] as JsonArray)?.Select(k => k?.GetValue<string>()).OfType<string>().ToHashSet() ?? [];
        string nome = dados["nome"]?.GetValue<string>() ?? new DirectoryInfo(pasta).Name;
        string versao = manifesto["versao"]?.GetValue<string>() ?? "";
        RodadasLocais.ComandoLocal comando = RodadasLocais.MontarDaEntrada(pasta, manifesto["entrada"] as JsonObject);
        int arquivos = (manifesto["arquivos"] as JsonArray)?.Count ?? 0;

        if (!AssinaturaDaPasta.ExisteChave)
        {
            throw new InvalidOperationException("Este PC ainda não tem a chave de assinatura: tente de novo para configurar.");
        }

        string texto = $"Assinar {nome} {versao}?\n\nPasta: {pasta}\nArquivos: {arquivos}, cada um com o seu SHA-256\n"
            + $"Comando: {comando.Descricao}\nHash do manifesto: {hash[..16]}…\n\n"
            + "Assinada, o Portal pode mandar esta pasta rodar nesta máquina, sem perguntar, enquanto os arquivos forem estes.";
        if (TomarAChaveAberta() is { } aberta)
        {
            using (aberta)
            {
                if (MessageBox.Show(this, texto, "Portal Biason · assinar a pasta", MessageBoxButtons.YesNo, MessageBoxIcon.Question,
                        MessageBoxDefaultButton.Button2) != DialogResult.Yes)
                {
                    return null;
                }

                ConferirDeclarada(aberta, declaradas);
                return AssinaturaDaPasta.Assinar(manifesto, aberta);
            }
        }

        string? aviso = null;
        for (int tentativa = 0; tentativa < 5; tentativa++)
        {
            string? senha = CaixaDaSenha.Pedir(this, "Portal Biason · assinar a pasta", texto, criar: false, aviso);
            if (senha is null)
            {
                return null;
            }

            using System.Security.Cryptography.ECDsa? chave = AssinaturaDaPasta.AbrirChave(senha);
            if (chave is null)
            {
                aviso = "A senha não confere.";
                continue;
            }

            ConferirDeclarada(chave, declaradas);
            return AssinaturaDaPasta.Assinar(manifesto, chave);
        }

        throw new InvalidOperationException("Senha errada vezes demais: nada foi assinado.");
    }

    private static void ConferirDeclarada(System.Security.Cryptography.ECDsa chave, HashSet<string> declaradas)
    {
        string keyId = AssinaturaDaPasta.KeyId(chave);
        if (declaradas.Count > 0 && !declaradas.Contains(keyId))
        {
            throw new InvalidOperationException($"A chave deste PC ({keyId}) não está na declaração vigente do Portal: tente assinar de novo para declará-la.");
        }
    }

    private System.Security.Cryptography.ECDsa? TomarAChaveAberta()
    {
        System.Security.Cryptography.ECDsa? chave = _chaveAberta;
        _chaveAberta = null;
        if (chave is not null && DateTime.UtcNow > _chaveAbertaAte)
        {
            chave.Dispose();
            return null;
        }

        return chave;
    }

    /// <summary>
    /// Antes de assinar (ADR-043): com a situação do Portal, a janela vê se já dá para assinar. Se falta a raiz, a
    /// declaração, a chave deste PC nela ou a declaração vence logo, pede a senha de assinatura (na primeira vez, cria a
    /// senha) e devolve <c>{raiz_pem, declaracao}</c> para a página mandar ao Portal. <c>{pronto: true}</c>: nada a fazer;
    /// <c>null</c>: a pessoa cancelou.
    /// </summary>
    private JsonNode? PrepararAssinatura(JsonObject dados)
    {
        JsonObject situacao = dados["situacao"] as JsonObject ?? throw new InvalidOperationException("O Portal não mandou a situação da assinatura.");
        switch (ConfiguracaoDaAssinatura.Avaliar(situacao))
        {
            case ConfiguracaoDaAssinatura.Passo.Pronto:
                return new JsonObject { ["pronto"] = true };
            case ConfiguracaoDaAssinatura.Passo.SemARaiz:
                throw new InvalidOperationException("A chave deste PC ainda não está declarada no Portal, e a raiz do Portal foi criada em outro PC: "
                    + "assine a pasta naquele PC, ou peça a quem tem a raiz para declarar a chave deste.");
        }

        if (situacao["pode_configurar"]?.GetValue<bool>() != true)
        {
            throw new InvalidOperationException("A assinatura ainda não está configurada neste PC: só um administrador configura (uma vez).");
        }

        bool primeira = ConfiguracaoDaAssinatura.Primeira;
        string texto = primeira
            ? "Primeira assinatura neste PC: crie a senha de assinatura. Ela protege as chaves que assinam as pastas, guardadas "
              + $"cifradas em {AssinaturaDaPasta.PastaDasChaves}. Guarde a senha num cofre de senhas: sem ela, não dá para assinar de novo."
            : "As chaves deste PC precisam ser declaradas (ou renovadas) no Portal. Digite a senha de assinatura.";
        string? aviso = null;
        for (int tentativa = 0; tentativa < 5; tentativa++)
        {
            string? senha = CaixaDaSenha.Pedir(this, "Portal Biason · senha de assinatura", texto, criar: primeira, aviso);
            if (senha is null)
            {
                return null;
            }

            Cursor = Cursors.WaitCursor;
            try
            {
                ConfiguracaoDaAssinatura.Feito feito = ConfiguracaoDaAssinatura.Configurar(situacao, senha, DateTimeOffset.UtcNow);
                _chaveAberta?.Dispose();
                _chaveAberta = feito.Conteudo;
                _chaveAbertaAte = DateTime.UtcNow.AddMinutes(5);
                return feito.Corpo;
            }
            catch (ConfiguracaoDaAssinatura.SenhaNaoConfere)
            {
                aviso = "A senha não confere.";
            }
            finally
            {
                Cursor = Cursors.Default;
            }
        }

        throw new InvalidOperationException("Senha errada vezes demais: nada foi configurado.");
    }

    /// <summary>"Publicar esta pasta": o ZIP (base64) para a página mandar ao Portal como versão nova, a assinar.</summary>
    private static JsonObject Empacotada(string pasta)
    {
        (byte[] zip, int arquivos) = PastasLocais.Empacotar(pasta);
        return new JsonObject
        {
            ["arquivo"] = $"{new DirectoryInfo(pasta).Name}.zip",
            ["zip_base64"] = Convert.ToBase64String(zip),
            ["tamanho"] = zip.Length,
            ["arquivos"] = arquivos,
        };
    }

    private static JsonNode Feito(Action acao)
    {
        acao();
        return true;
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
        corpo.Controls.Add(_abrirPortal);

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
