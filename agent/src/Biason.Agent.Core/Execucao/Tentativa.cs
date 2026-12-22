using System.Diagnostics;
using System.Security.Cryptography;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// Uma tentativa, do commit ao fim (plano, seção 7.4): renova o lease (se a primeira renovação falhar, não inicia), busca
/// a entrada por HTTPS, prepara e confere o pacote, monta a pasta de trabalho (só a conta que executa e o serviço), lança
/// pelo host de sessão num Job Object, repassa os eventos da automação, atende cancelar e "parar depois do item", envia os
/// prints e os arquivos e manda o fim. A pasta de trabalho é apagada no fim.
/// Pelo canal, a automação também pede (etapa 3): segredos e e-mail, que o núcleo pede ao Portal com a sessão e o escopo
/// desta tentativa, e guarda as imagens dos passos, cifradas (<see cref="PrintsCifrados"/>). Os campos ocultos dos
/// segredos entregues são mascarados em tudo o que sai da automação (<see cref="Mascara"/>).
/// </summary>
public sealed class Tentativa
{
    public static readonly TimeSpan PrazoDoAck = TimeSpan.FromSeconds(30);

    /// <summary>Sem pedido de força do Portal, cancelar espera isto antes de encerrar a árvore.</summary>
    public static readonly TimeSpan EsperaPadraoDoCancelamento = TimeSpan.FromSeconds(60);

    private const int MaximoDoTextoDoLog = 4000;

    /// <summary>A automação de certificação (<c>agent/eco</c>): o resultado dela vale como auto-teste da versão do núcleo.</summary>
    public const string ChaveDoEco = "biason.eco";

    /// <summary>Os pedidos que a automação pode fazer pelo canal e a rota do Portal de cada um (com o escopo da tentativa).</summary>
    private static readonly IReadOnlyDictionary<string, string> RotasDosPedidos = new Dictionary<string, string>(StringComparer.Ordinal)
    {
        ["segredos"] = "segredos",
        ["email"] = "emails",
        ["email_registro"] = "emails/registro",
    };

    private readonly JsonObject _oferta;
    private readonly JsonObject _commit;
    private readonly ILancador _lancador;
    private readonly PacotesDeAutomacao _pacotes;
    private readonly AmbientesPython _python;
    private readonly ISaidaParaOPortal _saida;
    private readonly Configuracao _config;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly object _trava = new();
    private readonly CancellationTokenSource _fim = new();
    private readonly TaskCompletionSource _cancelado = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly List<Task> _envios = [];
    private readonly Mascara _mascara = new();
    private readonly Queue<string> _finalDaSaida = new();
    private bool _saidaSoParaDiagnostico;
    private readonly PrintsCifrados _prints;
    private long _sequencia;
    private long _sequenciaDaAutomacao;
    private long _renovacoes;
    private DateTimeOffset _ultimaRenovacao;
    private long? _instanteDoLease;
    private DateTimeOffset? _prazoDoLease;
    private JsonObject? _paradaLocal;
    private DateTimeOffset? _forcarEm;
    private CanalDaAutomacao? _canal;
    private IProcessoLancado? _processo;
    private bool _cancelarAgora;
    private bool _perdida;
    private JsonObject? _pastaAssinada;
    private readonly bool _pedeAmbiente;
    private readonly IReadOnlyDictionary<string, string>? _ambienteDosDados;

    public Tentativa(
        JsonObject oferta,
        JsonObject commit,
        ILancador lancador,
        PacotesDeAutomacao pacotes,
        AmbientesPython python,
        ISaidaParaOPortal saida,
        Configuracao config,
        Registro registro,
        TimeProvider relogio,
        bool pedeAmbiente = false,
        IReadOnlyDictionary<string, string>? ambienteDosDados = null)
    {
        _oferta = oferta;
        _ambienteDosDados = ambienteDosDados;
        _pedeAmbiente = pedeAmbiente;
        _commit = commit;
        _lancador = lancador;
        _pacotes = pacotes;
        _python = python;
        _saida = saida;
        _config = config;
        _registro = registro;
        _relogio = relogio;
        Id = P.Texto(commit, "execution_attempt_id")!;
        Local = GerenteDeExecucoes.EhLocal(oferta);
        _prints = new PrintsCifrados(Path.Combine(config.PastaDeDados, "cifrados", Id));
    }

    public string Id { get; }

    /// <summary>Pasta local (Fase 5b): sem pacote; a janela lança o que a pessoa confirmou.</summary>
    public bool Local { get; }

    private string PastaDaTentativa => Path.Combine(_config.PastaDeDados, "execucoes", Id);

    private TimeSpan DuracaoDoLease => TimeSpan.FromSeconds(Numero(_oferta["timeouts"], "lease_duration_seconds") ?? 600);

    /// <summary><c>apos_item</c>: o próximo item não começa. <c>agora</c>: a automação tem até <paramref name="forcarEm"/>; depois, a árvore cai.</summary>
    public void Cancelar(bool aposItem, DateTimeOffset? forcarEm)
    {
        lock (_trava)
        {
            if (aposItem)
            {
                _canal?.Comandar("parar_apos_item");
                _registro.Info("execucao.parar_apos_item", "pedido para parar depois do item", new { tentativa = Id });
                return;
            }

            _cancelarAgora = true;
            if (_paradaLocal is null)
            {
                _forcarEm = forcarEm ?? _relogio.GetUtcNow() + EsperaPadraoDoCancelamento;
            }
            _canal?.Comandar("cancelar");
        }

        _registro.Info("execucao.cancelar", "pedido para cancelar", new { tentativa = Id });
        _cancelado.TrySetResult();
    }

    internal string PararLocal(string sid, string operador)
    {
        lock (_trava)
        {
            if (_processo is not { } processo || processo.Terminou.IsCompleted)
            {
                return "encerrada";
            }
            if (_paradaLocal is not null)
            {
                return "parando";
            }
            if (_perdida || _instanteDoLease is not { } lease)
            {
                return "lease_expirado";
            }
            TimeSpan restante = DuracaoDoLease - _relogio.GetElapsedTime(lease);
            if (_prazoDoLease is { } prazo)
            {
                TimeSpan restanteNoPortal = prazo - _saida.AgoraNoPortal();
                restante = restanteNoPortal < restante ? restanteNoPortal : restante;
            }
            if (restante <= TimeSpan.Zero)
            {
                return "lease_expirado";
            }
            DateTimeOffset forcarEm = _relogio.GetUtcNow()
                + (restante < EsperaPadraoDoCancelamento ? restante : EsperaPadraoDoCancelamento);
            string pedido = $"stop_{Guid.NewGuid():N}";
            string pedidoEm = Tempo.Formatar(_saida.AgoraNoPortal());
            _registro.Importante(Nivel.Info, 1030, "execucao.parada_local_pedida", "parada solicitada no console local",
                new { tentativa = Id, pedido, sid, operador, pedido_em = pedidoEm });
            _paradaLocal = new JsonObject { ["id"] = pedido, ["sid"] = sid, ["operador"] = operador, ["pedido_em"] = pedidoEm };
            _forcarEm = forcarEm;
            Cancelar(aposItem: false, _forcarEm);
            return "parando";
        }
    }

    public async Task ExecutarAsync()
    {
        CancellationToken fim = _fim.Token;
        Task? renovacao = null;
        Task<JsonObject>? pedidoDaEntrada = null;
        Task<Implantacao.ValoresDoAmbiente?>? pedidoDoAmbiente = null;
        var cronometro = Stopwatch.StartNew();
        var tempos = new Dictionary<string, long>(StringComparer.Ordinal);
        try
        {
            if (!await RenovarAsync(rodando: false, fim))
            {
                _registro.Aviso("execucao.sem_lease", "a primeira renovação do lease falhou: a tentativa não começa", new { tentativa = Id });
                return;
            }

            // O lease é renovado desde já: a primeira vez de uma versão Python baixa o runtime e monta o venv.
            renovacao = ManterLeaseAsync(fim);
            tempos["lease_ms"] = cronometro.ElapsedMilliseconds;
            // 0.5.3: a entrada e as variáveis de ambiente vêm do Portal enquanto o pacote e o Python são conferidos (os
            // pedidos não dependem um do outro); antes iam um depois do outro, e cada ida ao Portal somava.
            pedidoDaEntrada = BuscarEntradaAsync(fim);
            pedidoDoAmbiente = PedirAmbienteAsync(fim);
            JsonObject automacao = _oferta["automation"] as JsonObject ?? throw new FalhaDoPacote("PACKAGE_UNAVAILABLE", "oferta sem a automação");
            PacoteInstalado? pacote = null;
            EntradaDaAutomacao comoRodar;
            string? python = null;
            if (Local && GerenteDeExecucoes.EhPastaAssinada(_oferta))
            {
                // Fase 5c: a cadeia inteira aqui; os arquivos, a janela confere na pasta antes de rodar.
                ManifestoVerificado assinada = await _pacotes.VerificarPastaAsync(
                    _saida.Https, Sessao(), Id, P.Texto(automacao, "key") ?? "", P.Texto(automacao, "version") ?? "", fim);
                _pastaAssinada = PastaAssinadaParaAJanela(assinada.Manifesto);
                comoRodar = EntradaDaAutomacao.Local(P.Texto(_oferta, "execution_mode"));
                _registro.Info("execucao.pasta_assinada", "pasta assinada conferida pela cadeia", new
                {
                    tentativa = Id, chave = assinada.Manifesto.Chave, versao = assinada.Manifesto.Versao,
                    arquivos = assinada.Manifesto.Arquivos?.Count, key_id = assinada.AssinadoPor,
                });
            }
            else if (Local)
            {
                comoRodar = EntradaDaAutomacao.Local(P.Texto(_oferta, "execution_mode"));
            }
            else
            {
                pacote = await _pacotes.PrepararAsync(
                    _saida.Https,
                    Sessao(),
                    Id,
                    P.Texto(automacao, "key") ?? "",
                    P.Texto(automacao, "version") ?? "",
                    P.Texto(_oferta["package"], "sha256") ?? "",
                    fim);
                comoRodar = EntradaDaAutomacao.Do(pacote.Manifesto.Manifesto);
                tempos["pacote_ms"] = cronometro.ElapsedMilliseconds;
                python = comoRodar.UsaOCanal
                    ? await _python.PrepararAsync(_saida.Https, Sessao(), pacote, comoRodar.Modulo ?? "", fim)
                    : null;
                tempos["python_ms"] = cronometro.ElapsedMilliseconds;
            }

            JsonObject entrada = await pedidoDaEntrada;
            tempos["entrada_ms"] = cronometro.ElapsedMilliseconds;

            ContaDeExecucao conta = _lancador.Conta ?? throw new FalhaAoLancar("HOST_DE_SESSAO_AUSENTE", "o host de sessão desconectou");
            Pastas pastas = CriarPastas(conta.Sid);
            Termino termino = await RodarAsync(comoRodar, pacote, python, conta, pastas, entrada, pedidoDoAmbiente, cronometro, tempos, fim);
            if (_paradaLocal is not null)
            {
                // A árvore já encerrou. A confirmação deve entrar na fila mesmo se os uploads estiverem sem rede.
                Terminar(termino, declarado: null);
                await _fim.CancelAsync();
                Task[] envios;
                lock (_trava)
                {
                    envios = [.. _envios];
                }
                await Silenciar(Task.WhenAll(envios));
                return;
            }
            await Task.WhenAll(_envios);
            if (_perdida)
            {
                (_saida as SaidaDoNucleo)?.LeituraDaJanela?.Observar("execution.lost", new JsonObject { ["execution_attempt_id"] = Id });
                _registro.Aviso("execucao.perdida", "o Portal deixou de confirmar o lease: a tentativa terminou sem fim enviado", new { tentativa = Id });
                return;
            }

            await EnviarArquivosAsync(pastas.Artefatos, fim);
            Terminar(termino, comoRodar.UsaOCanal ? _canal?.FimDeclarado : null);
        }
        catch (FalhaDoPacote ex)
        {
            Falhar(ex.Codigo, ex.Message);
        }
        catch (FalhaAoLancar ex)
        {
            Falhar(ex.Codigo, ex.Message);
        }
        catch (RecusaDaMensagem ex)
        {
            _registro.Aviso("execucao.recusada_pelo_portal", "o Portal recusou uma mensagem desta tentativa", new { tentativa = Id, codigo = ex.Codigo });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or PortalInalcancavel)
        {
            Falhar("AGENT_ERROR", ex.Message);
        }
        finally
        {
            Observar(pedidoDaEntrada);
            Observar(pedidoDoAmbiente);
            await _fim.CancelAsync();
            if (renovacao is not null)
            {
                await Silenciar(renovacao);
            }

            if (_canal is not null)
            {
                await _canal.DisposeAsync();
            }

            ApagarPastas();
            _prints.Dispose();
            _fim.Dispose();
        }
    }

    private async Task<Termino> RodarAsync(
        EntradaDaAutomacao comoRodar,
        PacoteInstalado? pacote,
        string? python,
        ContaDeExecucao conta,
        Pastas pastas,
        JsonObject entrada,
        Task<Implantacao.ValoresDoAmbiente?> pedidoDoAmbiente,
        Stopwatch cronometro,
        Dictionary<string, long> tempos,
        CancellationToken fim)
    {
        string arquivoDoJob = Path.Combine(pastas.Trabalho, "job.json");
        File.WriteAllText(arquivoDoJob, new JsonObject
        {
            ["job_id"] = P.Texto(_oferta, "task_execution_id"),
            ["execucao_id"] = P.Texto(_oferta, "execution_id"),
            ["tentativa"] = Id,
            ["parametros"] = entrada["parametros"]?.DeepClone(),
            ["itens"] = entrada["itens"]?.DeepClone(),
        }.ToJsonString());

        var ambiente = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["PORTAL_JOB_ARQUIVO"] = arquivoDoJob,
            ["AUTOMATION_ATTEMPT_ID"] = Id,
            ["AUTOMATION_ARTIFACTS_PATH"] = pastas.Artefatos,
            ["AUTOMATION_TEMP_PATH"] = pastas.Temporaria,
            // A automação roda com -B; um Python filho dela (sem -I) também não grava __pycache__ nas pastas conferidas.
            ["PYTHONDONTWRITEBYTECODE"] = "1",
        };
        // Agent 0.5.0: as variáveis de ambiente da versão (os valores vêm do Portal agora, só para este processo). As da
        // plataforma, postas acima e abaixo, valem por cima; os valores sensíveis entram na máscara antes de a automação rodar.
        Implantacao.ValoresDoAmbiente? pedidos;
        try
        {
            pedidos = await pedidoDoAmbiente;
        }
        catch (Implantacao.FalhaDoAmbiente ex)
        {
            throw new FalhaAoLancar(ex.Codigo, ex.Detalhe);
        }

        tempos["ambiente_ms"] = cronometro.ElapsedMilliseconds;
        if (pedidos is { } valores)
        {
            if (valores.Faltando.Count > 0)
            {
                throw new FalhaAoLancar(Implantacao.FalhaDoAmbiente.Faltando,
                    $"faltam valores no Portal para {string.Join(", ", valores.Faltando)}: preencha em Requisitos da automação");
            }

            _mascara.Adicionar(valores.ParaMascarar);
            foreach ((string nome, string valor) in valores.Variaveis)
            {
                ambiente.TryAdd(nome, valor);
            }

            _registro.Info("execucao.ambiente", "variáveis de ambiente da automação recebidas",
                new { tentativa = Id, variaveis = valores.Variaveis.Keys.Order(StringComparer.Ordinal).ToList() }); // só os nomes
        }

        // Agent 0.5.0: a pasta de dados persistente da automação (fora do pacote assinado; o SDK dá em a.pasta_de_dados()).
        if (P.Texto(_oferta["automation"], "key") is { } chaveDosDados && PastaDeDados(chaveDosDados) is { } pastaDeDados)
        {
            PastaDaConta.Garantir(pastaDeDados, conta.Sid);
            ambiente[VariavelDaPastaDeDados] = pastaDeDados;
        }

        // Agent 0.5.0 (contracts/dados/v1): a identidade e a estrutura dos dados que esta máquina deve usar.
        foreach ((string nome, string valor) in _ambienteDosDados ?? new Dictionary<string, string>())
        {
            ambiente[nome] = valor;
        }

        // Fase 4: a configuração desta automação nesta máquina (o SDK lê com a.config); a mesma que os testes de prontidão usaram.
        if (!Local && Implantacao.ConfiguracoesDasAutomacoes.ArquivoExistente(_config.PastaDeDados, P.Texto(_oferta["automation"], "key")) is { } configuracao)
        {
            ambiente[Implantacao.ConfiguracoesDasAutomacoes.VariavelDoArquivo] = configuracao;
        }

        if (comoRodar.UsaOCanal)
        {
            lock (_trava)
            {
                _canal = new CanalDaAutomacao(conta.Sid, RepassarAsync, _registro, _relogio, AtenderPedidoAsync);
                _canal.Abrir();
                if (_cancelarAgora)
                {
                    _canal.Comandar("cancelar");
                }
            }

            ambiente["PORTAL_MODO"] = "agente";
            ambiente["AUTOMATION_EVENTS_PIPE"] = _canal.Nome;
            ambiente["AUTOMATION_EVENTS_TOKEN"] = _canal.Token;
            ambiente["PORTAL_ENVIO_EM_SEGUNDO_PLANO"] = "1";
        }

        (string executavel, IReadOnlyList<string> argumentos) = comoRodar.Comando(pacote?.Pasta ?? "", python);
        JsonObject? recursos = _oferta["resources"] as JsonObject;
        var pedido = new PedidoDeLancamento(
            Id,
            executavel,
            argumentos,
            pastas.Trabalho,
            ambiente,
            MemoriaMb: (int)Math.Clamp(Numero(recursos, "memory_mb") ?? 2048, 256, 16_384),
            Processos: 64,
            TempoMaximoSegundos: (int)Math.Clamp(Numero(_oferta["timeouts"], "max_duration_seconds") ?? 7200, 60, 86_400),
            // Com SDK, os eventos vêm pelo canal; a saída fica só para dizer por que a automação caiu (fim da saída no erro).
            CapturarSaida: true,
            Janela: comoRodar.Modo == "tela",
            PastaLocal: Local ? P.Texto(_oferta["automation"], "id") : null,
            PastaAssinada: _pastaAssinada);

        _saidaSoParaDiagnostico = comoRodar.UsaOCanal;
        if (pacote is not null)
        {
            PacotesDeAutomacao.ConferirDeNovo(pacote);
        }
        if (_perdida)
        {
            throw new FalhaAoLancar("LEASE_LOST", "o Portal deixou de confirmar o lease antes de a automação começar");
        }

        if (!comoRodar.UsaOCanal)
        {
            Emitir("execucao.iniciada", new JsonObject { ["versao_automacao"] = pacote?.Manifesto.Manifesto.Versao });
        }

        tempos["conferencia_ms"] = cronometro.ElapsedMilliseconds;
        IProcessoLancado processo = await _lancador.LancarAsync(pedido, AoSair, fim);
        tempos["lancada_ms"] = cronometro.ElapsedMilliseconds;
        // Quanto levou cada passo, do commit ao processo aberto (marcas acumuladas desde o commit).
        _registro.Info("execucao.preparo", "do commit ao lançamento", new { tentativa = Id, tempos });
        lock (_trava)
        {
            _processo = processo;
            if (_canal is not null)
            {
                _canal.PidPermitido = processo.Pid;
            }
        }

        _saida.Enfileirar("execution.started", new JsonObject
        {
            ["execution_offer_id"] = P.Texto(_commit, "execution_offer_id"),
            ["execution_attempt_id"] = Id,
            ["started_at"] = Tempo.Formatar(_saida.AgoraNoPortal()),
        });
        _registro.Info("execucao.iniciada", "automação lançada", new { tentativa = Id, pid = processo.Pid, modo = comoRodar.Modo, tipo = comoRodar.Tipo });

        Task<Termino> terminou = processo.Terminou;
        if (await Task.WhenAny(terminou, _cancelado.Task) != terminou)
        {
            // Cancelar agora: com SDK, a automação tem até o prazo de força para encerrar; depois a árvore inteira cai.
            // Sem SDK (PowerShell, .exe) não há como pedir: cai na hora.
            TimeSpan espera = comoRodar.UsaOCanal ? (_forcarEm ?? _relogio.GetUtcNow()) - _relogio.GetUtcNow() : TimeSpan.Zero;
            if (espera > TimeSpan.Zero && await Task.WhenAny(terminou, Task.Delay(espera, _relogio, CancellationToken.None)) == terminou)
            {
                return await terminou;
            }

            await processo.PararAsync();
        }

        return await terminou;
    }

    /// <summary>Um evento da automação (pelo canal) vai para a fila em disco, dentro de um <c>execution.event.batch</c>.</summary>
    private ValueTask RepassarAsync(JsonObject recebido)
    {
        var evento = (JsonObject)_mascara.Aplicar(recebido)!;
        EnfileirarEvento(evento);
        if (P.Texto(evento, "type") == "passo" && P.Texto(evento["payload"], "imagem_id") is { } imagem)
        {
            lock (_trava)
            {
                _envios.Add(EnviarImagemAsync(imagem));
            }
        }

        return ValueTask.CompletedTask;
    }

    private void EnfileirarEvento(JsonObject evento)
    {
        long sequencia = Interlocked.Increment(ref _sequencia);
        _saida.Enfileirar("execution.event.batch", new JsonObject
        {
            ["execution_attempt_id"] = Id,
            ["events"] = new JsonArray(new JsonObject
            {
                ["event_id"] = $"evt_{Guid.NewGuid():N}",
                ["event_sequence"] = sequencia,
                ["event_type"] = "automation.event",
                ["occurred_at"] = P.Texto(evento, "occurred_at"),
                ["payload"] = evento,
            }),
        });
    }

    /// <summary>
    /// Um pedido da automação pelo canal. Segredos e e-mail vão ao Portal com a sessão do núcleo, na rota da tentativa (o
    /// Portal confere que ela é deste Agent e está ativa); a resposta volta igual à do modo direto. Imagem: cifrada e
    /// guardada até o evento <c>passo</c> que a usa.
    /// </summary>
    private async Task<(int Status, JsonObject Corpo)> AtenderPedidoAsync(string pedido, JsonObject dados, CancellationToken fim)
    {
        if (pedido == "imagem")
        {
            return GuardarImagem(dados);
        }

        if (!RotasDosPedidos.TryGetValue(pedido, out string? rota))
        {
            return (404, new JsonObject { ["erro"] = $"pedido desconhecido: {(pedido.Length > 40 ? pedido[..40] : pedido)}" });
        }

        try
        {
            RespostaDoPortal resposta = await _saida.Https.PostarComSessaoAsync(
                $"{PortalHttps.Base}/attempts/{Uri.EscapeDataString(Id)}/{rota}", Sessao(), (JsonObject)dados.DeepClone(), fim);
            JsonObject corpo = resposta.Corpo ?? new JsonObject();
            if (pedido == "segredos" && resposta.Status == System.Net.HttpStatusCode.OK)
            {
                GuardarParaMascarar(corpo);
            }

            _registro.Info("execucao.pedido", "pedido da automação ao Portal", new { tentativa = Id, pedido, status = (int)resposta.Status });
            return ((int)resposta.Status, corpo);
        }
        catch (PortalInalcancavel ex)
        {
            return (503, new JsonObject { ["erro"] = $"Portal indisponível: {ex.Message}" });
        }
    }

    /// <summary>Os campos ocultos de cada segredo entregue passam a ser mascarados (o valor nunca vai para o log do Agent).</summary>
    private void GuardarParaMascarar(JsonObject corpo)
    {
        if (corpo["segredos"] is not JsonObject segredos)
        {
            return;
        }

        var valores = new List<string>();
        foreach ((_, JsonNode? segredo) in segredos)
        {
            if (segredo?["campos"] is not JsonObject campos)
            {
                continue;
            }

            var ocultos = (segredo["ocultos"] as JsonArray)?.Select(o => o?.GetValue<string>()).OfType<string>().ToHashSet(StringComparer.Ordinal) ?? [];
            foreach ((string campo, JsonNode? valor) in campos)
            {
                if (ocultos.Contains(campo) && valor is JsonValue v && v.TryGetValue(out string? texto))
                {
                    valores.Add(texto);
                }
            }
        }

        _mascara.Adicionar(valores);
    }

    private (int Status, JsonObject Corpo) GuardarImagem(JsonObject dados)
    {
        string? id = P.Texto(dados, "imagem_id");
        string? base64 = P.Texto(dados, "jpeg_base64");
        if (!PrintsCifrados.IdValido(id) || base64 is null)
        {
            return (400, new JsonObject { ["erro"] = "imagem_id ou jpeg_base64 fora do formato" });
        }

        try
        {
            _prints.Guardar(id!, Convert.FromBase64String(base64));
            return (201, new JsonObject { ["imagem_id"] = id });
        }
        catch (Exception ex) when (ex is FormatException or ArgumentException)
        {
            return (400, new JsonObject { ["erro"] = ex.Message });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            return (503, new JsonObject { ["erro"] = "não deu para guardar a imagem" });
        }
    }

    /// <summary>Automação sem SDK (PowerShell, <c>.exe</c>): cada linha da saída vira um <c>log</c>.</summary>
    private void AoSair(LinhaDeSaida linha)
    {
        string mascarado = _mascara.Aplicar(linha.Texto);
        if (_saidaSoParaDiagnostico)
        {
            lock (_finalDaSaida)
            {
                _finalDaSaida.Enqueue(mascarado.Length > 300 ? mascarado[..300] : mascarado);
                while (_finalDaSaida.Count > 12)
                {
                    _finalDaSaida.Dequeue();
                }
            }

            return;
        }

        string texto = mascarado.Length > MaximoDoTextoDoLog ? mascarado[..MaximoDoTextoDoLog] : mascarado;
        if (texto.Length == 0)
        {
            return;
        }

        Emitir("log", new JsonObject { ["nivel"] = linha.Erro ? "erro" : "info", ["texto"] = texto });
    }

    /// <summary>Evento escrito pelo próprio Agent em nome de uma automação sem SDK, no mesmo contrato.</summary>
    private void Emitir(string tipo, JsonObject payload)
    {
        long sequencia = Interlocked.Increment(ref _sequenciaDaAutomacao);
        EnfileirarEvento(new JsonObject
        {
            ["protocol_version"] = CanalDaAutomacao.Versao,
            ["event_id"] = Guid.NewGuid().ToString(),
            ["sequence"] = sequencia,
            ["type"] = tipo,
            ["occurred_at"] = Tempo.Formatar(_saida.AgoraNoPortal()),
            ["payload"] = payload,
        });
    }

    private void Terminar(Termino termino, JsonObject? declarado)
    {
        bool semCanal = _canal is null;
        string tipo;
        JsonObject? erro = null;
        string? situacao = P.Texto(declarado, "situacao");
        string? resumo = P.Texto(declarado, "resumo") is { } declarada ? _mascara.Aplicar(declarada) : null;
        switch (termino.Motivo)
        {
            case MotivoDoTermino.Tempo:
                tipo = "execution.timed_out";
                erro = Erro("TIMEOUT", "a automação passou do tempo máximo e foi encerrada");
                break;
            case MotivoDoTermino.Memoria:
            case MotivoDoTermino.Processos:
                tipo = "execution.failed";
                erro = Erro("RESOURCE_LIMIT", termino.Motivo == MotivoDoTermino.Memoria
                    ? "a automação passou do limite de memória e foi encerrada"
                    : "a automação abriu processos demais e foi encerrada");
                break;
            case MotivoDoTermino.HostCaiu:
                tipo = "execution.failed";
                erro = Erro("SESSION_HOST_LOST", "a sessão que executava a automação caiu");
                break;
            default:
                if (_cancelarAgora)
                {
                    tipo = "execution.cancelled";
                    situacao ??= "interrompida";
                }
                else if (situacao is not null)
                {
                    tipo = situacao == "erro" ? "execution.failed" : "execution.completed";
                }
                else if (termino.CodigoDeSaida == 0)
                {
                    tipo = "execution.completed";
                    situacao = "ok";
                }
                else
                {
                    tipo = "execution.failed";
                    situacao = "erro";
                    erro = Erro("EXIT_CODE", $"a automação saiu com o código {termino.CodigoDeSaida}{FinalDaSaida()}");
                }

                break;
        }

        if (_paradaLocal is not null && tipo == "execution.cancelled")
        {
            situacao = "interrompida";
        }

        if (tipo == "execution.failed" && erro is null)
        {
            // A automação declarou "erro" pelo SDK: o contrato do execution.failed exige o erro.
            erro = Erro("AUTOMATION_ERROR", ErroDeclarado(resumo, termino.CodigoDeSaida, FinalDaSaida()));
        }

        if (semCanal && termino.Motivo == MotivoDoTermino.Normal)
        {
            // Sem SDK, quem declara o fim é o Agent, pelo código de saída.
            Emitir("execucao.concluida", new JsonObject { ["situacao"] = situacao ?? "erro" });
        }

        long sequencia = Interlocked.Increment(ref _sequencia);
        var payload = new JsonObject
        {
            ["execution_attempt_id"] = Id,
            ["event_id"] = $"evt_{Guid.NewGuid():N}",
            ["event_sequence"] = sequencia,
            ["occurred_at"] = Tempo.Formatar(_saida.AgoraNoPortal()),
        };
        if (termino.CodigoDeSaida is { } codigo)
        {
            payload["exit_code"] = codigo;
        }

        if (situacao is not null || resumo is not null)
        {
            var resultado = new JsonObject();
            if (situacao is not null)
            {
                resultado["situacao"] = situacao;
            }

            if (resumo is not null)
            {
                resultado["resumo"] = resumo.Length > 500 ? resumo[..500] : resumo;
            }

            payload["result"] = resultado;
        }

        if (erro is not null)
        {
            payload["error"] = erro;
        }

        if (_paradaLocal is not null && tipo == "execution.cancelled")
        {
            payload["parada_local"] = _paradaLocal.DeepClone();
        }
        string mensagem = _saida.Enfileirar(tipo, payload);
        if (_paradaLocal is not null)
        {
            _registro.Importante(Nivel.Info, 1031, "execucao.parada_local_resultado", "desfecho da parada no console local",
                new { tentativa = Id, pedido = P.Texto(_paradaLocal, "id"), mensagem, tipo });
        }
        MarcarAutoTeste(tipo == "execution.completed" && situacao is null or "ok");
        _registro.Info("execucao.fim", "tentativa terminada", new { tentativa = Id, tipo, situacao, motivo = termino.Motivo.ToString(), codigo = termino.CodigoDeSaida });
    }

    /// <summary>
    /// O eco (a automação de certificação) rodou: o resultado fica para o vigia, que volta a versão em observação se ele
    /// falhou (plano, seção 9.2). Só o que de fato rodou conta; falha de preparo (Python não publicado, por exemplo) não
    /// decide nada.
    /// </summary>
    private void MarcarAutoTeste(bool ok)
    {
        if (P.Texto(_oferta["automation"], "key") != ChaveDoEco)
        {
            return;
        }

        try
        {
            VersoesNoDisco.MarcarAutoTeste(_config.PastaDeDados, Nucleo.Versao, ok, _relogio.GetUtcNow());
            _registro.Info("execucao.auto_teste", "o eco rodou nesta versão do núcleo", new { tentativa = Id, ok, versao = Nucleo.Versao });
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _registro.Aviso("execucao.auto_teste", "o resultado do eco não pôde ser gravado", new { erro = ex.Message });
        }
    }

    /// <summary>Falhou antes de rodar (pacote, lançamento): o fim vai com o código fixo.</summary>
    private void Falhar(string codigo, string detalhe)
    {
        if (_perdida)
        {
            // O Portal já desistiu desta tentativa (lease vencido): não há fim a mandar.
            _registro.Aviso("execucao.perdida", "o Portal deixou de confirmar o lease: a tentativa terminou sem fim enviado", new { tentativa = Id, codigo, detalhe });
            return;
        }

        _registro.Aviso("execucao.falhou", "a tentativa falhou antes de terminar", new { tentativa = Id, codigo, detalhe });
        long sequencia = Interlocked.Increment(ref _sequencia);
        _saida.Enfileirar("execution.failed", new JsonObject
        {
            ["execution_attempt_id"] = Id,
            ["event_id"] = $"evt_{Guid.NewGuid():N}",
            ["event_sequence"] = sequencia,
            ["occurred_at"] = Tempo.Formatar(_saida.AgoraNoPortal()),
            ["error"] = Erro(codigo.Length is > 1 and <= 64 ? codigo : "AGENT_ERROR", detalhe),
        });
    }

    /// <summary>
    /// O erro de quem declarou "erro" pelo SDK. Com resumo, só ele: o detalhe já está no log da execução, e o fim da
    /// saída colado nele deixava a mensagem ilegível no Portal e na janela. Sem resumo, o fim da saída se caiu.
    /// </summary>
    internal static string ErroDeclarado(string? resumo, int? codigoDeSaida, string finalDaSaida) =>
        resumo is { Length: > 0 } ? resumo
            : codigoDeSaida is { } saida && saida != 0 ? $"a automação declarou erro{finalDaSaida}" : "a automação declarou erro";

    /// <summary>As últimas linhas da saída de uma automação com SDK que caiu (o traceback do Python), já mascaradas.</summary>
    private string FinalDaSaida()
    {
        string texto;
        lock (_finalDaSaida)
        {
            texto = string.Join(" | ", _finalDaSaida.Where(linha => linha.Trim().Length > 0));
        }

        return texto.Length == 0 ? "" : $": {(texto.Length > 420 ? "…" + texto[^420..] : texto)}";
    }

    private static JsonObject Erro(string codigo, string mensagem) => new()
    {
        ["code"] = codigo,
        ["message"] = mensagem.Length > 500 ? mensagem[..500] : mensagem,
    };

    /// <summary>As variáveis de ambiente da versão (Agent 0.5.0), ou <c>null</c> se esta tentativa não as pede.</summary>
    private async Task<Implantacao.ValoresDoAmbiente?> PedirAmbienteAsync(CancellationToken fim)
    {
        if (Local || !_pedeAmbiente || P.Texto(_oferta["automation"], "key") is not { } chave
            || P.Texto(_oferta["automation"], "version") is not { } versao)
        {
            return null;
        }

        return await Implantacao.AmbienteDaAutomacao.PedirAsync(_saida.Https, Sessao(), chave, versao, "execucao", Id, fim);
    }

    /// <summary>Um pedido que ninguém mais vai esperar (a tentativa falhou antes) não deixa exceção sem observar.</summary>
    private static void Observar(Task? pedido) =>
        pedido?.ContinueWith(t => _ = t.Exception, CancellationToken.None, TaskContinuationOptions.OnlyOnFaulted, TaskScheduler.Default);

    private async Task<JsonObject> BuscarEntradaAsync(CancellationToken fim)
    {
        byte[] bytes = await _saida.Https.ObterAsync($"{PortalHttps.Base}/attempts/{Uri.EscapeDataString(Id)}/input", Sessao(), 8 * 1024 * 1024, fim)
            ?? throw new FalhaDoPacote("PACKAGE_UNAVAILABLE", "o Portal não entregou a entrada da tentativa");
        return JsonNode.Parse(bytes) as JsonObject ?? throw new FalhaDoPacote("PACKAGE_UNAVAILABLE", "entrada da tentativa fora do formato");
    }

    /// <summary><c>execution.lease.renew</c>; <c>false</c> se o Portal recusou ou não respondeu.</summary>
    private async Task<bool> RenovarAsync(bool rodando, CancellationToken fim)
    {
        long sequencia = Interlocked.Increment(ref _renovacoes);
        string id = _saida.Enfileirar("execution.lease.renew", new JsonObject
        {
            ["execution_attempt_id"] = Id,
            ["lease_id"] = P.Texto(_commit, "lease_id"),
            ["renewal_sequence"] = sequencia,
            ["running"] = rodando,
            ["observed_at"] = Tempo.Formatar(_saida.AgoraNoPortal()),
        });
        try
        {
            JsonObject ack = await _saida.EsperarAckAsync(id, PrazoDoAck, fim);
            string? estado = P.Texto(ack["result"], "status");
            if (estado is not null && estado != "active")
            {
                return false;
            }

            lock (_trava)
            {
                _ultimaRenovacao = _relogio.GetUtcNow();
                _instanteDoLease = _relogio.GetTimestamp();
                _prazoDoLease = Tempo.Ler(P.Texto(ack["result"], "expires_at"));
            }
            return true;
        }
        catch (Exception ex) when (ex is RecusaDaMensagem or TimeoutException)
        {
            _registro.Aviso("execucao.lease", "renovação do lease sem confirmação", new { tentativa = Id, erro = ex.Message });
            return false;
        }
    }

    /// <summary>Renova a cada terço do lease. Sem confirmação por um lease inteiro, o Portal já desistiu: a árvore cai.</summary>
    private async Task ManterLeaseAsync(CancellationToken fim)
    {
        TimeSpan intervalo = TimeSpan.FromSeconds(Math.Max(10, DuracaoDoLease.TotalSeconds / 3));
        while (!fim.IsCancellationRequested)
        {
            await Task.Delay(intervalo, _relogio, fim);
            if (await RenovarAsync(rodando: true, fim))
            {
                continue;
            }

            if (_relogio.GetUtcNow() - _ultimaRenovacao > DuracaoDoLease)
            {
                _perdida = true;
                IProcessoLancado? processo;
                lock (_trava)
                {
                    processo = _processo;
                }

                if (processo is not null)
                {
                    await processo.PararAsync();
                }

                return;
            }
        }
    }

    private async Task EnviarImagemAsync(string imagemId)
    {
        if (!PrintsCifrados.IdValido(imagemId))
        {
            return;
        }

        // A imagem veio pelo canal (cifrada): abre só na memória e apaga depois do envio.
        if (_prints.Abrir(imagemId) is { } jpeg)
        {
            await EnviarConteudoAsync(jpeg, $"passos/{imagemId}.jpg", "image/jpeg", () => _prints.Apagar(imagemId), _fim.Token);
            return;
        }

        // SDK anterior à 0.7.0: a imagem veio como arquivo na pasta de artefatos.
        string arquivo = Path.Combine(PastaDaTentativa, "artefatos", "passos", $"{imagemId}.jpg");
        await EnviarArquivoAsync(arquivo, $"passos/{imagemId}.jpg", "image/jpeg", _fim.Token);
    }

    /// <summary>No fim: o que a automação deixou na pasta de artefatos (menos <c>passos/</c>, que já foi na hora).</summary>
    private async Task EnviarArquivosAsync(string pasta, CancellationToken fim)
    {
        if (!Directory.Exists(pasta))
        {
            return;
        }

        foreach (string arquivo in Directory.EnumerateFiles(pasta, "*", SearchOption.AllDirectories).Order(StringComparer.Ordinal).Take(200))
        {
            string nome = Path.GetRelativePath(pasta, arquivo).Replace('\\', '/');
            if (nome.StartsWith("passos/", StringComparison.Ordinal) || nome.EndsWith(".tmp", StringComparison.Ordinal))
            {
                continue;
            }

            await EnviarArquivoAsync(arquivo, nome, "application/octet-stream", fim);
        }
    }

    /// <summary><c>artifact.created</c> → <c>PUT</c> na <c>upload_url</c> → <c>artifact.uploaded</c>; o arquivo sai do disco depois.</summary>
    private async Task EnviarArquivoAsync(string arquivo, string nome, string tipo, CancellationToken fim)
    {
        byte[] conteudo;
        try
        {
            if (!File.Exists(arquivo) || nome.Length > 255)
            {
                return;
            }

            conteudo = await File.ReadAllBytesAsync(arquivo, fim);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or OperationCanceledException)
        {
            _registro.Aviso("execucao.upload_falhou", "um arquivo da execução não foi enviado", new { tentativa = Id, nome, erro = ex.Message });
            return;
        }

        await EnviarConteudoAsync(conteudo, nome, tipo, () => File.Delete(arquivo), fim);
    }

    private async Task EnviarConteudoAsync(byte[] conteudo, string nome, string tipo, Action aoConfirmar, CancellationToken fim)
    {
        try
        {
            string sha256 = Convert.ToHexStringLower(SHA256.HashData(conteudo));
            string id = _saida.Enfileirar("artifact.created", new JsonObject
            {
                ["execution_attempt_id"] = Id,
                ["name"] = nome,
                ["content_type"] = tipo,
                ["size_bytes"] = conteudo.Length,
                ["sha256"] = sha256,
            });
            JsonObject ack = await _saida.EsperarAckAsync(id, PrazoDoAck, fim);
            JsonObject resultado = ack["result"] as JsonObject ?? throw new RecusaDaMensagem("SEM_RESULTADO", "artifact.created sem a URL de upload");
            string url = P.Texto(resultado, "upload_url") ?? throw new RecusaDaMensagem("SEM_RESULTADO", "sem upload_url");
            using var fluxo = new MemoryStream(conteudo, writable: false);
            System.Net.HttpStatusCode status = await _saida.Https.EnviarBytesAsync(url, Sessao(), fluxo, tipo, fim);
            if (status != System.Net.HttpStatusCode.OK)
            {
                _registro.Aviso("execucao.upload_recusado", "o Portal recusou o upload", new { tentativa = Id, nome, status = (int)status });
                return;
            }

            _saida.Enfileirar("artifact.uploaded", new JsonObject
            {
                ["artifact_id"] = P.Texto(resultado["artifact"], "id"),
                ["execution_attempt_id"] = Id,
                ["upload_session_id"] = P.Texto(resultado, "upload_session_id"),
                ["size_bytes"] = conteudo.Length,
                ["sha256"] = sha256,
            });
            aoConfirmar();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or RecusaDaMensagem or TimeoutException or PortalInalcancavel or OperationCanceledException)
        {
            _registro.Aviso("execucao.upload_falhou", "um arquivo da execução não foi enviado", new { tentativa = Id, nome, erro = ex.Message });
        }
    }

    /// <summary>
    /// <c>execucoes\&lt;tentativa&gt;\</c> com <c>trabalho</c>, <c>artefatos</c> e <c>temp</c>: sem herança, só o serviço e a
    /// conta que executa (S5, S6).
    /// </summary>
    private Pastas CriarPastas(string sidDaConta)
    {
        string raiz = PastaDaTentativa;
        PastaDaConta.Criar(raiz, sidDaConta);
        var pastas = new Pastas(Path.Combine(raiz, "trabalho"), Path.Combine(raiz, "artefatos"), Path.Combine(raiz, "temp"));
        Directory.CreateDirectory(pastas.Trabalho);
        Directory.CreateDirectory(Path.Combine(pastas.Artefatos, "passos"));
        Directory.CreateDirectory(pastas.Temporaria);
        return pastas;
    }

    private void ApagarPastas()
    {
        try
        {
            if (Directory.Exists(PastaDaTentativa))
            {
                Directory.Delete(PastaDaTentativa, recursive: true);
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _registro.Aviso("execucao.limpeza", "a pasta da execução não pôde ser apagada agora", new { tentativa = Id, erro = ex.Message });
        }
    }

    private string Sessao() => _saida.Sessao ?? throw new PortalInalcancavel("sem sessão com o Portal");

    /// <summary>O que a janela precisa da pasta assinada: cada arquivo (caminho, SHA-256, tamanho) e a entrada.</summary>
    internal static JsonObject PastaAssinadaParaAJanela(Manifesto manifesto)
    {
        var arquivos = new JsonArray();
        foreach (ArquivoDoPacote arquivo in manifesto.Arquivos ?? [])
        {
            arquivos.Add(new JsonObject { ["caminho"] = arquivo.Caminho, ["sha256"] = arquivo.Sha256, ["tamanho"] = arquivo.Tamanho });
        }

        Entrada entrada = manifesto.Entrada ?? throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, "pasta assinada sem entrada");
        var comoRodar = new JsonObject
        {
            ["modo"] = entrada.Modo switch { ModoDaEntrada.Tela => "tela", ModoDaEntrada.Navegador => "navegador", _ => "segundo_plano" },
            ["tipo"] = entrada.Tipo switch
            {
                TipoDaEntrada.PythonModule => "python-module",
                TipoDaEntrada.PythonFunction => "python-function",
                TipoDaEntrada.PowershellScript => "powershell-script",
                _ => "executable",
            },
        };
        if (entrada.Modulo is not null)
        {
            comoRodar["modulo"] = entrada.Modulo;
        }

        if (entrada.Funcao is not null)
        {
            comoRodar["funcao"] = entrada.Funcao;
        }

        return new JsonObject { ["arquivos"] = arquivos, ["entrada"] = comoRodar };
    }

    private static long? Numero(JsonNode? no, string campo) =>
        no is JsonObject objeto && objeto[campo] is JsonValue valor && valor.TryGetValue(out long numero) ? numero : null;

    private static async Task Silenciar(Task tarefa)
    {
        try
        {
            await tarefa;
        }
        catch (Exception)
        {
            // Já está encerrando.
        }
    }

    private sealed record Pastas(string Trabalho, string Artefatos, string Temporaria);

    /// <summary>A variável com a pasta de dados persistente da automação (contrato do SDK, Agent 0.5.0).</summary>
    public const string VariavelDaPastaDeDados = "PORTAL_PASTA_DE_DADOS";

    private string? PastaDeDados(string chave)
    {
        try
        {
            return _pacotes.PastaDeDadosDa(chave);
        }
        catch (FalhaDoPacote)
        {
            return null; // chave fora do contrato (pasta local antiga): sem pasta de dados
        }
    }
}
