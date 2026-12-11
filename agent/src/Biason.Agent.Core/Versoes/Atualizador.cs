using System.IO.Compression;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Versoes;

/// <summary>O que uma volta da atualização decidiu.</summary>
public enum DesfechoDaAtualizacao
{
    /// <summary>Nada a fazer (já na versão pedida, acima dela, ou a pedida já voltou para a anterior aqui).</summary>
    Nada,

    /// <summary>Versão nova preparada e troca pedida: o núcleo sai com <see cref="CodigosDeSaida.TrocarDeVersao"/>.</summary>
    TrocarDeVersao,

    /// <summary>Não deu agora (Portal fora, recusa da conferência): tenta de novo mais tarde ou com revisão nova.</summary>
    TentarDepois,

    /// <summary>Este núcleo é a versão nova em observação: olha de novo logo, para contar "ok" quando o vigia confirmar.</summary>
    EmObservacao,
}

/// <summary>Uma recusa da atualização com código fixo (vai no <c>error_code</c> do andamento).</summary>
public sealed class FalhaDaAtualizacao(string codigo, string detalhe) : Exception($"{codigo}: {detalhe}")
{
    public string Codigo { get; } = codigo;
}

/// <summary>
/// A atualização do Portal Biason pelo lado do núcleo (Fase 4, plano seção 9.2). O Portal manda o estado desejado
/// (<c>agent.desired_state</c>, <c>contracts/desired-state/v1</c>); se a versão pedida é maior que a deste núcleo, ele:
/// <list type="number">
/// <item>baixa o envelope e a declaração e confere a cadeia com a raiz pinada (antes de baixar o pacote);</item>
/// <item>baixa o pacote (no máximo o tamanho declarado) e confere tamanho, SHA-256 e cada arquivo do ZIP;</item>
/// <item>extrai para <c>versoes\.&lt;v&gt;.parcial\</c>, confere cada arquivo de novo e move para <c>versoes\&lt;v&gt;\</c>;</item>
/// <item>espera a máquina livre (recusa ofertas com <c>AGENT_UPDATING</c>) e pede a troca ao vigia.</item>
/// </list>
/// Cada passo é contado ao Portal em <c>agent.desired_state.status</c>. Nunca volta de versão por ordem do Portal; a
/// versão que já voltou para a anterior nesta máquina não é tentada de novo. Processo morto em qualquer passo: a
/// próxima volta recomeça do que estiver no disco (pasta parcial é refeita; pasta pronta é conferida e aproveitada).
/// </summary>
public sealed class Atualizador
{
    public const string ChaveDoAgent = "portal-biason";

    /// <summary>Recusa da conferência (assinatura, piso...): a mesma revisão é tentada de novo só depois disto.</summary>
    public static readonly TimeSpan EsperaDepoisDeRecusa = TimeSpan.FromMinutes(30);

    private readonly Configuracao _config;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly string _versao;
    private readonly PreparoAntecipado? _preparo;
    private readonly SemaphoreSlim _mudou = new(0);
    private readonly object _trava = new();
    private (long Revisao, long Aplicada, string Estado, string Versao, string? Codigo)? _contado;
    private Action<JsonObject>? _relatar;

    /// <param name="recursos">Fase 4: o que o Portal entende além do contrato básico (sem ele, o de <c>estado\recursos.json</c>).</param>
    public Atualizador(Configuracao config, Registro registro, TimeProvider relogio, string versaoDesteNucleo,
                       PreparoAntecipado? preparo = null, RecursosDoPortal? recursos = null)
    {
        _config = config;
        _registro = registro;
        _relogio = relogio;
        _versao = versaoDesteNucleo;
        _preparo = preparo;
        Recursos = recursos ?? new RecursosDoPortal(config.PastaDoEstado);
    }

    /// <summary>Fase 4: os <c>recursos</c> do último estado desejado recebido.</summary>
    public RecursosDoPortal Recursos { get; }

    /// <summary>Esperando a máquina ficar livre ou já aplicando: ofertas novas são recusadas com <c>AGENT_UPDATING</c>.</summary>
    public bool Atualizando { get; internal set; }

    /// <summary>A troca de versão espera as execuções em andamento terminarem, no máximo por isto.</summary>
    public static readonly TimeSpan PrazoDaMaquinaLivre = TimeSpan.FromHours(72);

    /// <summary>Há execução em andamento (o núcleo liga ao gerente das execuções).</summary>
    public Func<bool> MaquinaOcupada { get; set; } = () => false;

    /// <summary>Chegou uma revisão nova do estado desejado (Fase 3: o núcleo manda o inventário de novo).</summary>
    public Action? RevisaoNova { get; set; }

    /// <summary>
    /// Agent 0.5.0 (<c>contracts/dados/v1</c>): chegou uma revisão nova do estado desejado (os bloqueios dos dados que ela
    /// traz valem por cima do registro local).
    /// </summary>
    public Action<JsonObject>? EstadoDesejadoNovo { get; set; }

    /// <summary>A versão que está sendo preparada (para o status público).</summary>
    public string? VersaoEmPreparo { get; private set; }

    private string Dados => _config.PastaDeDados;

    private string ArquivoDoDesejado => Path.Combine(_config.PastaDoEstado, "estado-desejado.json");

    private string ArquivoDoLocal => Path.Combine(_config.PastaDoEstado, "atualizacao.json");

    /// <summary>A última revisão do estado desejado aplicada por inteiro (vai no <c>agent.connect</c>).</summary>
    public long RevisaoAplicada => LerLocal().RevisaoAplicada;

    /// <summary>
    /// <c>agent.desired_state</c>: guarda se a revisão é maior que a guardada. <c>null</c> se o documento não serve
    /// (o ack recusa); <c>true</c> se mudou (a atualização acorda).
    /// <para>
    /// Fase 4: os <c>recursos</c> valem de qualquer revisão (o Portal atualizado manda de novo a mesma revisão, agora com
    /// eles). Mudaram na mesma revisão: o documento é guardado de novo (traz a configuração) e a atualização acorda.
    /// </para>
    /// </summary>
    public bool? Receber(JsonObject? payload)
    {
        if (payload is null || payload["revision"] is not JsonValue revisaoNo || !revisaoNo.TryGetValue(out long revisao) || revisao < 1
            || payload["agent"] is not JsonObject agent || !VersaoSemVer.EhValida(P.Texto(agent, "version"))
            || !VersaoSemVer.EhValida(P.Texto(agent, "minimum_version")))
        {
            return null;
        }

        bool recursosMudaram = Recursos.Receber(payload);
        lock (_trava)
        {
            long guardada = Revisao(LerDesejado());
            if (guardada > revisao || (guardada == revisao && !recursosMudaram))
            {
                if (recursosMudaram)
                {
                    _mudou.Release();
                    RevisaoNova?.Invoke();
                }

                return false;
            }

            ArquivoAtomico.GravarTexto(ArquivoDoDesejado, payload.ToJsonString());
        }

        EstadoDesejadoNovo?.Invoke(payload);
        _mudou.Release();
        RevisaoNova?.Invoke();
        return true;
    }

    /// <summary>O estado desejado guardado (a conferência das ofertas, Fase 4).</summary>
    public JsonObject? Desejado() => LerDesejado();

    /// <summary>Acorda a volta da atualização agora (ex.: o host de sessão conectou e os testes de prontidão esperavam).</summary>
    public void Acordar() => _mudou.Release();

    /// <summary>Espera um estado desejado novo ou o tempo passar.</summary>
    public async Task EsperarAsync(TimeSpan ate, CancellationToken cancelamento)
    {
        await _mudou.WaitAsync(ate, cancelamento);
    }

    /// <summary>
    /// Uma volta. <paramref name="contar"/> põe o andamento na fila de saída; <paramref name="relatar"/>, o relatório da
    /// implantação (Fase 4, só com o recurso <c>implantacao</c>).
    /// </summary>
    public async Task<DesfechoDaAtualizacao> ConvergirAsync(
        PortalHttps portal,
        Func<string?> token,
        Action<JsonObject> contar,
        bool contarDeNovo,
        CancellationToken cancelamento,
        Action<JsonObject>? relatar = null)
    {
        _relatar = relatar;
        if (contarDeNovo)
        {
            _contado = null;
        }

        JsonObject? desejado = LerDesejado();
        long revisao = Revisao(desejado);
        if (desejado?["agent"] is not JsonObject agent || P.Texto(agent, "version") is not { } alvo || !VersaoSemVer.EhValida(alvo))
        {
            return DesfechoDaAtualizacao.Nada;
        }

        string? minimo = P.Texto(agent, "minimum_version");
        EstadoLocal local = LerLocal();
        PonteiroDaVersao ponteiro = VersoesNoDisco.LerPonteiro(Dados);

        if (ponteiro.EmObservacao && ponteiro.Atual == _versao)
        {
            Contar(contar, revisao, local, "em_observacao", _versao, null, ponteiro.ObservandoDesde);
            return DesfechoDaAtualizacao.EmObservacao;
        }

        if (VersaoSemVer.Comparar(alvo, _versao) <= 0)
        {
            bool pronto = await PrepararConteudoAsync(desejado, revisao, portal, token, contar, local, "ok", _versao, null, null, cancelamento);
            if (pronto) local = Aplicada(local, revisao);
            Contar(contar, revisao, local, "ok", _versao, null, null);
            return pronto ? DesfechoDaAtualizacao.Nada : DesfechoDaAtualizacao.TentarDepois;
        }

        if (ponteiro.Ruim(alvo) is { } ruim)
        {
            bool pronto = await PrepararConteudoAsync(desejado, revisao, portal, token, contar, local, "voltou_para_anterior",
                alvo, ruim.Codigo, ruim.Em, cancelamento);
            if (pronto) local = Aplicada(local, revisao);
            Contar(contar, revisao, local, "voltou_para_anterior", alvo, ruim.Codigo, ruim.Em);
            return pronto ? DesfechoDaAtualizacao.Nada : DesfechoDaAtualizacao.TentarDepois;
        }

        if (local.Falha is { } falha && falha.Versao == alvo && falha.Revisao == revisao && _relogio.GetUtcNow() - falha.Em < EsperaDepoisDeRecusa)
        {
            Contar(contar, revisao, local, "falhou", alvo, falha.Codigo, falha.Em);
            return DesfechoDaAtualizacao.TentarDepois;
        }

        if (token() is not { } sessao)
        {
            return DesfechoDaAtualizacao.TentarDepois;
        }

        VersaoEmPreparo = alvo;
        try
        {
            return await PrepararAsync(portal, sessao, alvo, minimo, revisao, local, contar, cancelamento);
        }
        catch (PublicacaoRecusada ex)
        {
            return Recusar(contar, revisao, alvo, ex.Codigo.ParaContrato(), ex.Detalhe);
        }
        catch (FalhaDaAtualizacao ex)
        {
            return Recusar(contar, revisao, alvo, ex.Codigo, ex.Message);
        }
        catch (PortalInalcancavel ex)
        {
            _registro.Aviso("atualizacao.sem_portal", "não deu para baixar a versão agora; tento de novo depois", new { versao = alvo, erro = ex.Message });
            return DesfechoDaAtualizacao.TentarDepois;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
        {
            return Recusar(contar, revisao, alvo, "PREPARO_FALHOU", $"{ex.GetType().Name}: {ex.Message}");
        }
        finally
        {
            if (!Atualizando)
            {
                VersaoEmPreparo = null;
            }
        }
    }

    private async Task<DesfechoDaAtualizacao> PrepararAsync(
        PortalHttps portal,
        string sessao,
        string alvo,
        string? minimo,
        long revisao,
        EstadoLocal local,
        Action<JsonObject> contar,
        CancellationToken cancelamento)
    {
        Contar(contar, revisao, local, "baixando", alvo, null, null);
        string baseDaVersao = $"{PortalHttps.Base}/agent/versoes/{Uri.EscapeDataString(alvo)}";
        byte[] envelope = await portal.ObterAsync($"{baseDaVersao}/manifesto", sessao, Limites.BytesDoEnvelope, cancelamento)
            ?? throw new FalhaDaAtualizacao("VERSAO_INDISPONIVEL", "o Portal não tem esta versão");
        byte[] declaracao = await portal.ObterAsync($"{PortalHttps.Base}/confianca/declaracao", sessao, Limites.BytesDaDeclaracao, cancelamento)
            ?? throw new FalhaDaAtualizacao("SEM_DECLARACAO", "o Portal não tem declaração de chaves");

        // A cadeia (raiz pinada → declaração → manifesto, com o piso) antes de baixar o pacote.
        Contar(contar, revisao, local, "verificando", alvo, null, null);
        (DeclaracaoVerificada declarada, ManifestoVerificado manifesto, string piso) =
            ConferirAntesDoPacote(envelope, declaracao, LerRaiz(), _relogio, local.SequenciaVista, local.Piso, minimo, alvo);

        // Um download por vez: o que sobrou de uma volta anterior (recusada ou cortada) sai antes.
        string recebidos = VersoesNoDisco.PastaDosRecebidos(Dados);
        Directory.CreateDirectory(recebidos);
        foreach (string sobra in Directory.EnumerateFiles(recebidos, "*.zip"))
        {
            File.Delete(sobra);
        }

        string recebido = Path.Combine(recebidos, $"{alvo}.zip");
        await using (var arquivo = new FileStream(recebido, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            if (!await portal.BaixarAsync($"{baseDaVersao}/pacote", sessao, arquivo, manifesto.Manifesto.Pacote!.Tamanho, cancelamento))
            {
                throw new FalhaDaAtualizacao("VERSAO_INDISPONIVEL", "o Portal não entregou o pacote");
            }
        }

        FalharSePedido("baixado");
        VerificadorDePublicacao.VerificarPacote(manifesto, recebido);
        local = GravarLocal(local with { SequenciaVista = declarada.Sequencia, Piso = Maior(piso, manifesto.Manifesto.VersaoMinima) });

        Contar(contar, revisao, local, "preparando", alvo, null, null);
        Preparar(alvo, recebido, envelope, declaracao);
        File.Delete(recebido);

        // Fase 5: a partir daqui as ofertas são recusadas (AGENT_UPDATING) e a troca espera as execuções em andamento
        // terminarem, no máximo 72 h (D17: atualiza quando a máquina estiver livre).
        Atualizando = true;
        Contar(contar, revisao, local, "aguardando_maquina_livre", alvo, null, null);
        DateTimeOffset desde = _relogio.GetUtcNow();
        while (MaquinaOcupada() && _relogio.GetUtcNow() - desde < PrazoDaMaquinaLivre)
        {
            await Task.Delay(TimeSpan.FromSeconds(5), _relogio, cancelamento);
        }

        Contar(contar, revisao, local, "aplicando", alvo, null, null);
        VersoesNoDisco.PedirTroca(Dados, alvo);
        FalharSePedido("pedido");
        _registro.Importante(Nivel.Info, 1020, "atualizacao.pronta", $"Portal Biason {alvo} conferida e preparada; o serviço troca agora",
            new { versao = alvo, de = _versao, assinado_por = manifesto.AssinadoPor });
        return DesfechoDaAtualizacao.TrocarDeVersao;
    }

    /// <summary>
    /// A conferência antes de baixar o pacote: declaração pela raiz pinada (validade e sequência já vista), manifesto
    /// assinado por chave declarada com o papel <c>agent</c>, não abaixo do piso (o maior entre o guardado aqui e o que o
    /// Portal mandou) e do tipo, chave e versão pedidos. Recusa com <see cref="PublicacaoRecusada"/>.
    /// </summary>
    internal static (DeclaracaoVerificada Declarada, ManifestoVerificado Manifesto, string Piso) ConferirAntesDoPacote(
        byte[] envelope,
        byte[] declaracao,
        string? raizPem,
        TimeProvider relogio,
        long sequenciaVista,
        string? pisoGuardado,
        string? minimoDoPortal,
        string alvo)
    {
        var verificador = new VerificadorDePublicacao(raizPem, relogio);
        DeclaracaoVerificada declarada = verificador.VerificarDeclaracao(declaracao, sequenciaVista);
        string piso = Maior(pisoGuardado, minimoDoPortal);
        ManifestoVerificado manifesto = VerificadorDePublicacao.VerificarManifesto(envelope, declarada, piso);
        VersaoInstalada.ConferirIdentidade(manifesto.Manifesto, TipoDePublicacao.Agent, ChaveDoAgent, alvo);
        return (declarada, manifesto, piso);
    }

    /// <summary>Extrai e confere numa pasta parcial (oculta para o vigia) e só então move para o nome da versão.</summary>
    private void Preparar(string alvo, string recebido, byte[] envelope, byte[] declaracao)
    {
        string destino = VersoesNoDisco.PastaDaVersao(Dados, alvo);
        if (Directory.Exists(destino))
        {
            try
            {
                VersaoInstalada.Conferir(destino, LerRaiz(), TipoDePublicacao.Agent, ChaveDoAgent, alvo);
                return; // já preparada numa volta anterior (o processo morreu depois de mover)
            }
            catch (PublicacaoRecusada)
            {
                Directory.Delete(destino, recursive: true);
            }
        }

        string parcial = Path.Combine(VersoesNoDisco.PastaDasVersoes(Dados), $".{alvo}.parcial");
        if (Directory.Exists(parcial))
        {
            Directory.Delete(parcial, recursive: true);
        }

        string nucleo = Path.GetFullPath(Path.Combine(parcial, VersaoInstalada.PastaDoNucleo));
        Directory.CreateDirectory(nucleo);
        using (ZipArchive zip = ZipFile.OpenRead(recebido))
        {
            foreach (ZipArchiveEntry entrada in zip.Entries)
            {
                if (entrada.FullName.EndsWith('/'))
                {
                    continue;
                }

                string caminho = Path.GetFullPath(Path.Combine(nucleo, entrada.FullName));
                if (!caminho.StartsWith(nucleo + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                {
                    throw new FalhaDaAtualizacao("MANIFESTO_INVALIDO", $"caminho fora da pasta: {entrada.FullName}");
                }

                Directory.CreateDirectory(Path.GetDirectoryName(caminho)!);
                entrada.ExtractToFile(caminho, overwrite: false);
            }
        }

        File.WriteAllBytes(Path.Combine(parcial, VersaoInstalada.ArquivoDoEnvelope), envelope);
        File.WriteAllBytes(Path.Combine(parcial, VersaoInstalada.ArquivoDaDeclaracao), declaracao);
        FalharSePedido("extraido");
        VersaoInstalada.Conferir(parcial, LerRaiz(), TipoDePublicacao.Agent, ChaveDoAgent, alvo);
        Directory.Move(parcial, destino);
        FalharSePedido("movido");
    }

    private DesfechoDaAtualizacao Recusar(Action<JsonObject> contar, long revisao, string alvo, string codigo, string detalhe)
    {
        EstadoLocal local = GravarLocal(LerLocal() with { Falha = new FalhaGuardada(alvo, revisao, codigo, _relogio.GetUtcNow()) });
        Contar(contar, revisao, local, "falhou", alvo, codigo, null);
        _registro.Importante(Nivel.Erro, 1021, "atualizacao.recusada", $"A versão {alvo} do Portal Biason foi recusada ({codigo}); continua na {_versao}",
            new { versao = alvo, codigo, detalhe });
        return DesfechoDaAtualizacao.TentarDepois;
    }

    /// <summary>Põe o andamento na fila só quando muda (ou quando <c>contarDeNovo</c> zerou a memória, numa conexão nova).</summary>
    private Task<bool> PrepararConteudoAsync(JsonObject desejado, long revisao, PortalHttps portal, Func<string?> token,
        Action<JsonObject> contar, EstadoLocal local, string estado, string versao, string? codigo, DateTimeOffset? desde,
        CancellationToken cancelamento)
    {
        return _preparo?.ConvergirAsync(revisao, desejado["automations"] as JsonArray, desejado["runtimes"] as JsonArray, portal, token,
            () => Revisao(LerDesejado()) == revisao, () =>
            {
                _contado = null;
                Contar(contar, revisao, local, estado, versao, codigo, desde);
            }, cancelamento, Recursos.ComImplantacao, _relatar) ?? Task.FromResult(true);
    }

    private void Contar(Action<JsonObject> contar, long revisao, EstadoLocal local, string estado, string versao, string? codigo, DateTimeOffset? desde)
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        var atual = (revisao, local.RevisaoAplicada, estado, versao, codigo);
        if (_contado == atual)
        {
            return;
        }

        DateTimeOffset inicio = desde ?? agora;
        _contado = atual;
        var item = new JsonObject
        {
            ["kind"] = "agent",
            ["key"] = ChaveDoAgent,
            ["version"] = versao,
            ["state"] = estado,
            ["since"] = Tempo.Formatar(inicio),
        };
        if (codigo is not null)
        {
            item["error_code"] = codigo;
        }

        var itens = new JsonArray(item);
        if (_preparo is not null)
        {
            foreach (JsonObject andamento in _preparo.Itens(revisao)) itens.Add(andamento.DeepClone());
        }
        var status = new JsonObject
        {
            ["revision_applied"] = local.RevisaoAplicada,
            ["revision_target"] = revisao,
            ["observed_at"] = Tempo.Formatar(agora),
            ["items"] = itens,
        };
        Caber(status, P.MaximoDe("agent.desired_state.status") - 1_024);
        contar(status);
    }

    /// <summary>
    /// O andamento cabe numa mensagem (<c>max_message_bytes</c>): passou, os motivos de cada item ficam em 5, depois em 1,
    /// e por fim saem os últimos itens (o do Agent, o primeiro, nunca). Melhor um andamento curto que a mensagem recusada.
    /// </summary>
    internal static void Caber(JsonObject status, int limite)
    {
        if (Tamanho(status) <= limite || status["items"] is not JsonArray itens)
        {
            return;
        }

        foreach (int maximo in new[] { 5, 1 })
        {
            foreach (JsonObject item in itens.OfType<JsonObject>())
            {
                if (item["motivos"] is JsonArray motivos)
                {
                    while (motivos.Count > maximo)
                    {
                        motivos.RemoveAt(motivos.Count - 1);
                    }
                }
            }

            if (Tamanho(status) <= limite)
            {
                return;
            }
        }

        while (itens.Count > 1 && Tamanho(status) > limite)
        {
            itens.RemoveAt(itens.Count - 1);
        }
    }

    private static int Tamanho(JsonNode no) => System.Text.Encoding.UTF8.GetByteCount(no.ToJsonString());

    private string? LerRaiz()
    {
        try
        {
            return _config.ArquivoDaRaiz is { } arquivo && File.Exists(arquivo) ? File.ReadAllText(arquivo) : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private static string Maior(string? a, string? b)
    {
        string primeira = VersaoSemVer.EhValida(a) ? a! : "0.0.0";
        return VersaoSemVer.EhValida(b) && VersaoSemVer.Comparar(b!, primeira) > 0 ? b! : primeira;
    }

    private static long Revisao(JsonObject? desejado) =>
        desejado?["revision"] is JsonValue valor && valor.TryGetValue(out long revisao) ? revisao : 0;

    private JsonObject? LerDesejado()
    {
        try
        {
            return File.Exists(ArquivoDoDesejado) ? JsonNode.Parse(File.ReadAllBytes(ArquivoDoDesejado)) as JsonObject : null;
        }
        catch (Exception ex) when (ex is IOException or JsonException)
        {
            return null;
        }
    }

    private EstadoLocal Aplicada(EstadoLocal local, long revisao) =>
        revisao > local.RevisaoAplicada ? GravarLocal(local with { RevisaoAplicada = revisao }) : local;

    private EstadoLocal LerLocal()
    {
        try
        {
            if (File.Exists(ArquivoDoLocal) && JsonNode.Parse(File.ReadAllBytes(ArquivoDoLocal)) is JsonObject lido)
            {
                FalhaGuardada? falha = lido["falha"] is JsonObject f && P.Texto(f, "versao") is { } v && P.Texto(f, "codigo") is { } c
                    ? new FalhaGuardada(v, f["revisao"]?.GetValue<long>() ?? 0, c, Tempo.Ler(P.Texto(f, "em")) ?? DateTimeOffset.UnixEpoch)
                    : null;
                return new EstadoLocal(
                    lido["revisao_aplicada"]?.GetValue<long>() ?? 0,
                    lido["sequencia_vista"]?.GetValue<long>() ?? 0,
                    P.Texto(lido, "piso"),
                    falha);
            }
        }
        catch (Exception ex) when (ex is IOException or JsonException or InvalidOperationException or FormatException)
        {
            _registro.Aviso("atualizacao.estado_ilegivel", "estado local da atualização ilegível; começando do zero", new { erro = ex.Message });
        }

        return new EstadoLocal(0, 0, null, null);
    }

    private EstadoLocal GravarLocal(EstadoLocal local)
    {
        var json = new JsonObject
        {
            ["revisao_aplicada"] = local.RevisaoAplicada,
            ["sequencia_vista"] = local.SequenciaVista,
            ["piso"] = local.Piso,
        };
        if (local.Falha is { } falha)
        {
            json["falha"] = new JsonObject
            {
                ["versao"] = falha.Versao,
                ["revisao"] = falha.Revisao,
                ["codigo"] = falha.Codigo,
                ["em"] = Tempo.Formatar(falha.Em),
            };
        }

        ArquivoAtomico.GravarTexto(ArquivoDoLocal, json.ToJsonString());
        return local;
    }

    /// <summary>Só nos testes (<c>--falhar-em</c>): o núcleo morre de repente neste passo, uma vez.</summary>
    private void FalharSePedido(string passo)
    {
        if (_config.FalharEm != passo)
        {
            return;
        }

        string marca = Path.Combine(_config.PastaDoEstado, $"falhou-em-{passo}");
        if (File.Exists(marca))
        {
            return;
        }

        File.WriteAllText(marca, Tempo.Formatar(_relogio.GetUtcNow()));
        _registro.Aviso("teste.falha_injetada", "falha injetada: o núcleo morre agora", new { passo });
        // Morte seca (TerminateProcess), como uma queda: nada de finally, sem a janela de erro do Windows.
        System.Diagnostics.Process.GetCurrentProcess().Kill();
    }

    /// <summary>
    /// <c>estado\atualizacao.json</c>: a última revisão aplicada, a maior sequência de declaração vista, o piso (maior
    /// <c>versao_minima</c> aceita) e a última recusa.
    /// </summary>
    private sealed record EstadoLocal(long RevisaoAplicada, long SequenciaVista, string? Piso, FalhaGuardada? Falha);

    private sealed record FalhaGuardada(string Versao, long Revisao, string Codigo, DateTimeOffset Em);
}
