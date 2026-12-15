using System.Collections.Concurrent;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Portal;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>O que a conferência dos dados decidiu na implantação (antes dos testes de prontidão).</summary>
/// <param name="Situacao"><c>ok</c>, <c>aguardando</c> (com o <paramref name="Motivo"/> do contrato), <c>esperar</c> (volta depois,
/// sem mudar o registro) ou <c>falhou</c> (com o <paramref name="Codigo"/>).</param>
public sealed record ConferenciaDosDados(string Situacao, string? Motivo, string? Codigo, string Detalhe)
{
    public static readonly ConferenciaDosDados Ok = new("ok", null, null, "");

    /// <summary>O motivo vem do estado na hora (bloqueio, principal fora): passa sozinho, sem marcar a versão como pendente.</summary>
    public bool Passageiro => Motivo is MotivoBloqueado or MotivoPrincipalIndisponivel;

    public const string MotivoSemDados = "dados:sem_dados";
    public const string MotivoIdentidade = "dados:identidade";
    public const string MotivoEstrutura = "dados:estrutura";
    public const string MotivoBloqueado = "dados:bloqueado";
    public const string MotivoPrincipalIndisponivel = "dados:principal_indisponivel";
}

/// <summary>
/// Os dados das automações nesta máquina (<c>contracts/dados/v1</c>, ADR-071 e ADR-072). Recebe os passos do Portal
/// (<c>agent.dados.pedido</c>), roda cada um fora do tratamento do comando e conta as etapas e o fim
/// (<c>agent.dados.andamento</c>) pela fila de saída; guarda os bloqueios (<see cref="RegistroDosDados"/>), recusa as ofertas
/// de automação bloqueada ou sem os dados certos e confere os dados na implantação.
/// <list type="bullet">
/// <item>Um passo por vez em cada automação (os outros esperam a vez); o mesmo <c>passo</c> pedido de novo recebe o mesmo
/// andamento final, sem rodar de novo. Passo que o núcleo anterior deixou no meio: <c>falhou</c> na próxima partida.</item>
/// <item>As rotinas são as do SDK (<see cref="RotinasDeManutencao"/>), na conta que executa; o Agent nunca lê o conteúdo.
/// Restaurar, inicializar e migrar sobre dados que existem: só com <c>substituir</c> (migrar sempre) e com um backup de
/// proteção antes, e com as ofertas da automação recusadas enquanto rodam.</item>
/// <item>Backups em <c>backups\&lt;chave&gt;\</c>, transferências em <c>transferencias\&lt;operação&gt;\</c> (pastas protegidas:
/// o serviço e a conta que executa). O dump enviado pelo Portal (origem <c>envio</c>, ADR-075) é baixado para a pasta da
/// operação e sai no fim do passo. A pasta de dados da automação nunca é apagada aqui.</item>
/// </list>
/// </summary>
public sealed class DadosDasAutomacoes
{
    public const string TipoDoAndamento = "agent.dados.andamento";

    /// <summary>Entre dois andamentos só de progresso da transferência (a mudança de etapa sai sempre).</summary>
    public static readonly TimeSpan IntervaloDoProgresso = TimeSpan.FromSeconds(2);

    public const string ArquivoExportado = "exportado.backup";
    public const string ArquivoRecebido = "recebido.backup";

    /// <summary>O dump enviado pelo Portal (origem <c>envio</c>, ADR-075), em <c>transferencias\&lt;operação&gt;\</c>.</summary>
    public const string ArquivoEnviado = "envio.dump";

    private readonly string _pastaDeDados;
    private readonly int _porta;
    private readonly string _hostname;
    private readonly RegistroDosDados _local;
    private readonly RotinasDeManutencao _rotinas;
    private readonly IVersoesParaManutencao _versoes;
    private readonly DestinatarioDaTransferencia _destinatario;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly ConcurrentDictionary<string, SemaphoreSlim> _porChave = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, Task> _emAndamento = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, RemetenteDaTransferencia> _remetentes = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, string> _gravando = new(StringComparer.Ordinal);
    private readonly CancellationTokenSource _parar = new();
    private Action<string, JsonObject>? _enfileirar;
    private Func<DateTimeOffset>? _agora;
    private ISaidaParaOPortal? _saida;

    public DadosDasAutomacoes(Configuracao config, RegistroDosDados local, RotinasDeManutencao rotinas, IVersoesParaManutencao versoes,
        Registro registro, TimeProvider relogio, DestinatarioDaTransferencia? destinatario = null)
    {
        ArgumentNullException.ThrowIfNull(config);
        _pastaDeDados = config.PastaDeDados;
        _porta = config.PortaDeTransferencia;
        _hostname = config.Hostname;
        _local = local;
        _rotinas = rotinas;
        _versoes = versoes;
        _registro = registro;
        _relogio = relogio;
        _destinatario = destinatario ?? new DestinatarioDaTransferencia(registro, relogio);
    }

    public RegistroDosDados Local => _local;

    /// <summary>Há execução desta automação (aceita ou rodando) nesta máquina (o núcleo liga ao gerente das execuções).</summary>
    public Func<string, bool> Executando { get; set; } = _ => false;

    /// <summary>O estado desejado guardado (o item da automação: dados e variáveis de ambiente).</summary>
    public Func<JsonObject?> Desejado { get; set; } = () => null;

    /// <summary>Os dados de uma automação mudaram (restaurados, desbloqueados...): a implantação confere de novo.</summary>
    public Action? Mudou { get; set; }

    public string PastaDosBackups(string chave) => Path.Combine(PastasDoServico.Pasta(_pastaDeDados, "backups"), chave);

    public string PastaDaTransferencia(string operacaoId) => Path.Combine(PastasDoServico.Pasta(_pastaDeDados, "transferencias"), NomeSeguro(operacaoId));

    /// <summary>A fila de saída do núcleo (vale entre conexões: é em disco). Fecha os passos que o núcleo anterior deixou no meio.</summary>
    public void Ligar(ISaidaParaOPortal saida)
    {
        ArgumentNullException.ThrowIfNull(saida);
        _saida = saida;
        Ligar((tipo, payload) => saida.Enfileirar(tipo, payload), saida.AgoraNoPortal);
    }

    /// <summary>Só a fila e o relógio do Portal (os testes, sem Portal).</summary>
    public void Ligar(Action<string, JsonObject> enfileirar, Func<DateTimeOffset> agora)
    {
        _enfileirar = enfileirar;
        _agora = agora;
        foreach (PassoDosDados interrompido in _local.SemFim())
        {
            if (_emAndamento.ContainsKey(interrompido.Passo))
            {
                continue;
            }

            JsonObject final = Final(interrompido.Inicio, "falhou", CodigosDosDados.RotinaFalhou,
                "o Agent reiniciou no meio deste passo e nada foi confirmado; peça o passo de novo", null);
            _local.Terminar(interrompido.Passo, final);
            _registro.Aviso("dados.passo_interrompido", "um passo dos dados ficou no meio quando o núcleo parou; contado como falha",
                new { passo = interrompido.Passo, operacao_id = interrompido.OperacaoId, chave = interrompido.Chave });
            Enfileirar(final);
        }
    }

    /// <summary>
    /// <c>agent.dados.pedido</c>. <c>false</c>: sem como identificar o passo (o ack recusa). <c>true</c>: aceito; o passo roda
    /// fora daqui (ou, repetido, o andamento final guardado vai de novo; fora do contrato, vai <c>recusado</c>).
    /// </summary>
    public bool Receber(JsonObject? payload)
    {
        if (PedidoDeDados.Identificacao(payload) is not { } id)
        {
            return false;
        }

        if (_local.Passo(id.Passo) is { } guardado)
        {
            if (guardado.Final is { } final)
            {
                Enfileirar((JsonObject)final.DeepClone());
            }
            else if (!_emAndamento.ContainsKey(id.Passo))
            {
                JsonObject interrompido = Final(guardado.Inicio, "falhou", CodigosDosDados.RotinaFalhou,
                    "o Agent reiniciou no meio deste passo e nada foi confirmado; peça o passo de novo", null);
                _local.Terminar(id.Passo, interrompido);
                Enfileirar(interrompido);
            }

            return true; // em andamento: o fim sai quando terminar
        }

        JsonObject inicio = Andamento(id.OperacaoId, id.Passo, id.Acao, id.Chave, id.ConjuntoId, "em_andamento", "preparando");
        PedidoDeDados? pedido = PedidoDeDados.Ler(payload, out string motivo);
        string? argumentos = pedido?.ConferirArgumentos();
        if (pedido is null || argumentos is not null)
        {
            JsonObject recusa = Final(inicio, "recusado", CodigosDosDados.PedidoInvalido, $"pedido fora do contrato: {argumentos ?? motivo}", null);
            _local.Terminar(id.Passo, recusa);
            _registro.Aviso("dados.pedido_invalido", "pedido de dados fora do contrato; recusado",
                new { passo = id.Passo, operacao_id = id.OperacaoId, acao = id.Acao, chave = id.Chave, motivo = argumentos ?? motivo });
            Enfileirar(recusa);
            return true;
        }

        _local.Comecar(id.Passo, id.OperacaoId, id.Chave, inicio);
        _registro.Info("dados.pedido", "passo dos dados recebido",
            new { passo = pedido.Passo, operacao_id = pedido.OperacaoId, acao = pedido.Acao, chave = pedido.Chave, versao = pedido.Versao });
        var comecar = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        Task tarefa = Task.Run(async () =>
        {
            await comecar.Task;
            try
            {
                await ProcessarAsync(pedido, inicio);
            }
            finally
            {
                _emAndamento.TryRemove(pedido.Passo, out _);
            }
        });
        _emAndamento[pedido.Passo] = tarefa;
        comecar.SetResult();
        return true;
    }

    /// <summary>Os passos rodando agora (os testes esperam por eles).</summary>
    public Task Andamentos() => Task.WhenAll(_emAndamento.Values.ToArray());

    /// <summary>
    /// A oferta de uma automação com os dados bloqueados nesta máquina (registro local, ou operação gravando agora) é recusada
    /// com <c>DADOS_BLOQUEADOS</c>; a que depende da principal fora do ar, ou cuja última conferência dos dados falhou, com
    /// <c>DADOS_INDISPONIVEIS</c>. Recusar não é falha da automação: o job volta para a fila.
    /// </summary>
    public (string Codigo, string Motivo)? ConferirOferta(JsonObject oferta, JsonObject? desejado)
    {
        ArgumentNullException.ThrowIfNull(oferta);
        if (GerenteDeExecucoes.EhLocal(oferta) || P.Texto(oferta["automation"], "key") is not { } chave)
        {
            return null;
        }

        JsonObject? dados = ItemDoDesejado(desejado, chave, P.Texto(oferta["automation"], "version"))?["dados"] as JsonObject;
        if (_gravando.TryGetValue(chave, out string? acao))
        {
            return (CodigosDosDados.OfertaBloqueada, $"uma operação nos dados desta automação está rodando nesta máquina ({acao})");
        }

        if (_local.BloqueioDe(chave, P.Texto(dados, "conjunto")) is { } bloqueio)
        {
            return (CodigosDosDados.OfertaBloqueada, $"as gravações desta automação estão suspensas nesta máquina ({bloqueio.Motivo})");
        }

        if (dados is null)
        {
            return null;
        }

        if (P.Texto(dados, "papel") == "usa_principal" && dados["principal_disponivel"] is JsonValue v && v.TryGetValue(out bool disponivel) && !disponivel)
        {
            return (CodigosDosDados.OfertaIndisponivel, "a máquina principal dos dados desta automação não está disponível");
        }

        if (_local.Validacao(chave) is { Ok: false } validacao && validacao.Identidade == P.Texto(dados, "identidade"))
        {
            return (CodigosDosDados.OfertaIndisponivel, $"os dados desta automação nesta máquina não estão prontos ({validacao.Motivo ?? validacao.Codigo})");
        }

        return null;
    }

    /// <summary>
    /// O estado desejado novo chegou: o <c>dados.bloqueio</c> de cada automação vale por cima do registro local (com
    /// bloqueio, grava; sem, tira).
    /// </summary>
    public void AplicarEstadoDesejado(JsonObject? desejado)
    {
        bool mudou = false;
        foreach (JsonObject item in (desejado?["automations"] as JsonArray ?? []).OfType<JsonObject>())
        {
            if (P.Texto(item, "kind") != "A" || P.Texto(item, "key") is not { } chave || !PedidoDeDados.ChaveValida(chave)
                || item["dados"] is not JsonObject dados || !dados.ContainsKey("bloqueio"))
            {
                continue;
            }

            string? bloqueio = P.Texto(dados, "bloqueio");
            BloqueioDosDados? atual = _local.Bloqueio(chave);
            if (bloqueio is not null && PedidoDeDados.MotivosDeBloqueio.Contains(bloqueio) && atual?.Motivo != bloqueio)
            {
                _local.Bloquear(chave, bloqueio, P.Texto(dados, "conjunto"), "estado_desejado");
                _registro.Info("dados.bloqueio_do_portal", "o estado desejado bloqueou as gravações da automação", new { chave, bloqueio });
                mudou = true;
            }
            else if (bloqueio is null && atual is not null)
            {
                _local.Desbloquear(chave);
                _registro.Info("dados.desbloqueio_do_portal", "o estado desejado liberou as gravações da automação", new { chave, antes = atual.Motivo });
                mudou = true;
            }
        }

        if (mudou)
        {
            Mudou?.Invoke();
        }
    }

    /// <summary>
    /// A etapa <c>configuracao</c> da implantação, depois de gravar a configuração e antes dos testes: confere o bloqueio, a
    /// principal e, se a versão declara <c>manutencao.validar</c>, roda a rotina com a identidade esperada.
    /// </summary>
    public async Task<ConferenciaDosDados> ConferirNaImplantacaoAsync(string chave, string versao, JsonObject item, DescricaoDaVersao? descricao,
        string? python, string pastaDoPacote, PortalHttps portal, string? sessao, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(item);
        if (item["dados"] is not JsonObject dados || P.Texto(dados, "identidade") is not { } identidade)
        {
            return ConferenciaDosDados.Ok;
        }

        string? bloqueio = P.Texto(dados, "bloqueio") ?? _local.BloqueioDe(chave, P.Texto(dados, "conjunto"))?.Motivo;
        // Destino de uma transferência (passo 6 de contracts/dados/v1): recebe o conjunto oficial ainda bloqueado e o Portal
        // só troca a principal depois da validação e dos testes de prontidão, que não gravam. A oferta continua recusada
        // pelo bloqueio (ConferirOferta).
        bool destinoDaTransferencia = bloqueio == "transferencia" && P.Texto(dados, "papel") != "principal";
        if (bloqueio is not null && !destinoDaTransferencia)
        {
            return new ConferenciaDosDados("aguardando", ConferenciaDosDados.MotivoBloqueado, null,
                $"as gravações desta automação estão suspensas nesta máquina ({bloqueio})");
        }

        if (P.Texto(dados, "papel") == "usa_principal" && dados["principal_disponivel"] is JsonValue v && v.TryGetValue(out bool disponivel) && !disponivel)
        {
            return new ConferenciaDosDados("aguardando", ConferenciaDosDados.MotivoPrincipalIndisponivel, null,
                "a máquina principal dos dados não está disponível");
        }

        if (python is null || !RotinasDeManutencao.Declara(descricao, "validar"))
        {
            return ConferenciaDosDados.Ok; // sem a rotina, o Agent não tem como conferir: segue como antes
        }

        if (!_rotinas.HostConectado)
        {
            return new ConferenciaDosDados("esperar", null, null, "esperando alguém entrar no Windows com a conta que executa para conferir os dados");
        }

        ValoresDoAmbiente? variaveis = null;
        if (AmbienteDaAutomacao.Pede(item))
        {
            try
            {
                variaveis = await AmbienteDaAutomacao.PedirAsync(portal, sessao ?? "", chave, versao, "teste", null, cancelamento);
            }
            catch (FalhaDoAmbiente ex)
            {
                return new ConferenciaDosDados("esperar", null, null, $"esperando o Portal entregar as variáveis de ambiente para conferir os dados ({ex.Detalhe})");
            }
        }

        ResultadoDaManutencao resultado;
        try
        {
            resultado = await _rotinas.RodarAsync(new PedidoDeManutencao("validar", chave, versao,
                new VersaoParaManutencao(pastaDoPacote, python, descricao), Identidade: identidade, Ambiente: AmbienteDosDados(dados),
                Variaveis: variaveis), cancelamento);
        }
        catch (FalhaDosDados ex) when (ex.Codigo == CodigosDosDados.SemHost)
        {
            return new ConferenciaDosDados("esperar", null, null, ex.Detalhe);
        }

        (string? codigo, string? motivo, string detalhe) = Avaliar(resultado, identidade, descricao?.EstruturaDosDados);
        _local.GuardarValidacao(new ValidacaoDosDados(chave, identidade, codigo is null, motivo, codigo, _relogio.GetUtcNow()));
        if (codigo is null)
        {
            return ConferenciaDosDados.Ok;
        }

        return motivo is not null
            ? new ConferenciaDosDados("aguardando", motivo, codigo, detalhe)
            : new ConferenciaDosDados("falhou", null, codigo, detalhe);
    }

    /// <summary>
    /// <c>PORTAL_CONJUNTO_DE_DADOS</c> (a identidade dos dados) e <c>PORTAL_ESTRUTURA_DOS_DADOS</c> do item <c>dados</c> do
    /// estado desejado: vão no processo da automação, dos testes e das rotinas.
    /// </summary>
    public static IReadOnlyDictionary<string, string> AmbienteDosDados(JsonNode? dados)
    {
        var ambiente = new Dictionary<string, string>(StringComparer.Ordinal);
        if (P.Texto(dados, "identidade") is { } identidade && PedidoDeDados.UuidValido(identidade))
        {
            ambiente["PORTAL_CONJUNTO_DE_DADOS"] = identidade;
            if (dados?["estrutura"] is JsonValue e && e.TryGetValue(out int estrutura))
            {
                ambiente["PORTAL_ESTRUTURA_DOS_DADOS"] = estrutura.ToString(System.Globalization.CultureInfo.InvariantCulture);
            }
        }

        return ambiente;
    }

    /// <summary>
    /// A marca do registro com os dados: mudou o conjunto, a identidade, a estrutura, o papel ou o tipo, a versão confere
    /// os dados e passa nos testes de novo (o venv não é refeito). O bloqueio e a principal fora não entram: passam sozinhos.
    /// </summary>
    public static string Marca(string marca, JsonNode? item)
    {
        if (item?["dados"] is not JsonObject dados)
        {
            return marca;
        }

        string doConjunto = string.Join('|', new[] { "conjunto", "identidade", "estrutura", "papel", "tipo" }
            .Select(campo => $"{campo}={dados[campo]?.ToJsonString() ?? "null"}"));
        return Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes($"{marca}|dados:{doConjunto}")));
    }

    /// <summary>Fecha as portas de transferência e para os passos (o núcleo está parando).</summary>
    public async Task PararAsync()
    {
        await _parar.CancelAsync();
        foreach (RemetenteDaTransferencia remetente in _remetentes.Values)
        {
            await remetente.DisposeAsync();
        }

        _remetentes.Clear();
        try
        {
            await Andamentos().WaitAsync(TimeSpan.FromSeconds(10));
        }
        catch (Exception)
        {
            // Parando: o que ficou no meio vira falha na próxima partida.
        }
    }

    // ------------------------------------------------------------------ o passo

    private async Task ProcessarAsync(PedidoDeDados pedido, JsonObject inicio)
    {
        CancellationToken parar = _parar.Token;
        SemaphoreSlim vez = _porChave.GetOrAdd(pedido.Chave, _ => new SemaphoreSlim(1, 1));
        JsonObject final;
        try
        {
            await vez.WaitAsync(parar);
        }
        catch (OperationCanceledException)
        {
            return;
        }

        try
        {
            var passo = new Passo(this, pedido);
            passo.Etapa("preparando");
            try
            {
                JsonObject resultado = await ExecutarAsync(passo, parar);
                final = Final(inicio, "concluido", null, null, resultado);
                _registro.Info("dados.passo_concluido", "passo dos dados concluído",
                    new { passo = pedido.Passo, operacao_id = pedido.OperacaoId, acao = pedido.Acao, chave = pedido.Chave });
            }
            catch (FalhaDosDados ex)
            {
                final = Final(inicio, ex.Recusado ? "recusado" : "falhou", ex.Codigo, ex.Detalhe, ex.Resultado);
                _registro.Aviso("dados.passo_falhou", $"o passo {pedido.Acao} dos dados não deu certo: {ex.Detalhe}",
                    new { passo = pedido.Passo, operacao_id = pedido.OperacaoId, acao = pedido.Acao, chave = pedido.Chave, codigo = ex.Codigo, recusado = ex.Recusado });
            }
            catch (OperationCanceledException) when (parar.IsCancellationRequested)
            {
                return; // o núcleo está parando: a próxima partida conta a falha
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or FalhaDoPacote or InvalidOperationException
                                           or System.Security.Cryptography.CryptographicException or PortalInalcancavel)
            {
                string detalhe = $"{ex.GetType().Name}: {ex.Message}";
                final = Final(inicio, "falhou", CodigosDosDados.RotinaFalhou, detalhe, null);
                _registro.Erro("dados.passo_erro", $"o passo {pedido.Acao} dos dados falhou: {ex.Message}",
                    new { passo = pedido.Passo, operacao_id = pedido.OperacaoId, acao = pedido.Acao, chave = pedido.Chave, tipo = ex.GetType().Name });
            }
        }
        finally
        {
            ApagarEnvio(pedido); // origem envio: o arquivo baixado só serve a este passo (deu certo ou não)
            vez.Release();
        }

        _local.Terminar(pedido.Passo, final);
        Enfileirar(final);
    }

    private Task<JsonObject> ExecutarAsync(Passo passo, CancellationToken parar) => passo.Pedido.Acao switch
    {
        "validar" => ValidarAsync(passo, parar),
        "inicializar" => InicializarAsync(passo, parar),
        "backup" => BackupAsync(passo, parar),
        "testar_backup" => TestarBackupAsync(passo, parar),
        "restaurar" => RestaurarAsync(passo, parar),
        "migrar" => MigrarAsync(passo, parar),
        "diagnosticar" => DiagnosticarAsync(passo, parar),
        "exportar" => ExportarAsync(passo, parar),
        "receber" => ReceberAsync(passo, parar),
        "bloquear" => BloquearAsync(passo, parar),
        "desbloquear" => Task.FromResult(Desbloquear(passo)),
        "descartar" => DescartarAsync(passo),
        _ => throw new FalhaDosDados(CodigosDosDados.PedidoInvalido, "ação desconhecida", recusado: true),
    };

    private async Task<JsonObject> ValidarAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        passo.Etapa("validando");
        ResultadoDaManutencao r = await RodarAsync(pedido, "validar", versao, parar, identidade: pedido.Conjunto.Identidade);
        (string? codigo, string? motivo, string detalhe) = Avaliar(r, pedido.Conjunto.Identidade, versao.Descricao?.EstruturaDosDados);
        _local.GuardarValidacao(new ValidacaoDosDados(pedido.Chave, pedido.Conjunto.Identidade, codigo is null, motivo, codigo, _relogio.GetUtcNow()));
        Mudou?.Invoke();
        JsonObject resultado = ResultadoDe(r);
        if (codigo is not null)
        {
            throw new FalhaDosDados(codigo, detalhe) { Resultado = resultado };
        }

        return resultado;
    }

    private async Task<JsonObject> DiagnosticarAsync(Passo passo, CancellationToken parar)
    {
        VersaoParaManutencao versao = await LocalizarAsync(passo.Pedido, parar);
        passo.Etapa("validando");
        ResultadoDaManutencao r = await RodarAsync(passo.Pedido, "diagnosticar", versao, parar);
        JsonObject resultado = ResultadoDe(r);
        return r.Ok ? resultado : throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "o diagnóstico falhou")) { Resultado = resultado };
    }

    private async Task<JsonObject> InicializarAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        ExigirRotina(versao, "inicializar");
        ExigirSemExecucao(pedido.Chave);
        using (Gravando(pedido.Chave, "inicializar"))
        {
            JsonObject? protecao = await ProtegerSePrecisoAsync(passo, versao, sempre: false, parar);
            passo.Etapa("preparando");
            ResultadoDaManutencao r = await RodarAsync(pedido, "inicializar", versao, parar, identidade: pedido.Conjunto.Identidade,
                substituir: pedido.Substituir);
            JsonObject resultado = ComProtecao(ResultadoDe(r), protecao);
            if (!r.Ok)
            {
                throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "a inicialização falhou")) { Resultado = resultado };
            }

            Mudou?.Invoke();
            return resultado;
        }
    }

    private async Task<JsonObject> BackupAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        ExigirRotina(versao, "backup");
        passo.Etapa("exportando");
        if (pedido.Local is { } local)
        {
            // Pasta autorizada (rede ou outra unidade): quem grava é a rotina, na conta que executa (o serviço não
            // alcança a rede); vale o SHA-256 que o SDK mediu.
            string id = NovoId("bkp");
            string arquivo = Path.Combine(local, $"{pedido.Chave}_{id}.backup");
            ResultadoDaManutencao r = await RodarAsync(pedido, "backup", versao, parar, arquivo: arquivo, identidade: pedido.Conjunto.Identidade);
            if (!r.Ok)
            {
                throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "o backup falhou")) { Resultado = ResultadoDe(r) };
            }

            if (r.Arquivo is null)
            {
                throw new FalhaDosDados(CodigosDosDados.RotinaFalhou, "a rotina de backup não contou o arquivo gerado (caminho, tamanho e SHA-256)");
            }

            JsonObject resultado = ResultadoDe(r);
            resultado["arquivo"] = Arquivo(id, r.Arquivo.Tamanho, r.Arquivo.Sha256, r.Arquivo.Caminho, r.Estrutura, r.Identidade);
            return resultado;
        }

        (JsonObject arquivoGerado, ResultadoDaManutencao rotina) = await BackupProtegidoAsync(passo, versao, parar);
        JsonObject saida = ResultadoDe(rotina);
        saida["arquivo"] = arquivoGerado;
        return saida;
    }

    private async Task<JsonObject> TestarBackupAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        ExigirRotina(versao, "testar_backup");
        Origem origem = await ResolverOrigemAsync(passo, parar);
        passo.Etapa("restaurando");
        ResultadoDaManutencao r = await RodarAsync(pedido, "testar_backup", versao, parar, arquivo: origem.Caminho, identidade: pedido.Conjunto.Identidade);
        ConferirDepois(origem, r);
        JsonObject resultado = ResultadoDe(r);
        if (!r.Ok)
        {
            throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "o teste do backup falhou")) { Resultado = resultado };
        }

        return resultado;
    }

    private async Task<JsonObject> RestaurarAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        ExigirRotina(versao, "restaurar");
        ExigirSemExecucao(pedido.Chave);
        Origem origem = await ResolverOrigemAsync(passo, parar);
        using (Gravando(pedido.Chave, "restaurar"))
        {
            JsonObject? protecao = await ProtegerSePrecisoAsync(passo, versao, sempre: false, parar);
            passo.Etapa("restaurando");
            // Cópia independente: o conjunto.identidade do pedido já é a nova (a que esta máquina deve ter); para o SDK,
            // --identidade é a do conjunto de origem e precisa ser outra. Vai só --nova-identidade.
            ResultadoDaManutencao r = await RodarAsync(pedido, "restaurar", versao, parar, arquivo: origem.Caminho,
                identidade: pedido.NovaIdentidade is null ? pedido.Conjunto.Identidade : null, novaIdentidade: pedido.NovaIdentidade,
                substituir: pedido.Substituir);
            JsonObject resultado = ComProtecao(ResultadoDe(r), protecao);
            try
            {
                ConferirDepois(origem, r);
            }
            catch (FalhaDosDados ex)
            {
                throw new FalhaDosDados(ex.Codigo, ex.Detalhe) { Resultado = resultado };
            }

            if (!r.Ok)
            {
                throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "a restauração falhou")) { Resultado = resultado };
            }

            Mudou?.Invoke();
            return resultado;
        }
    }

    private async Task<JsonObject> MigrarAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
        ExigirRotina(versao, "migrar");
        int alvo = pedido.EstruturaAlvo ?? versao.Descricao?.EstruturaDosDados
            ?? throw new FalhaDosDados(CodigosDosDados.PedidoInvalido, "migrar sem estrutura_alvo e a versão não declara persistencia.estrutura", recusado: true);
        ExigirSemExecucao(pedido.Chave);
        using (Gravando(pedido.Chave, "migrar"))
        {
            JsonObject? protecao = await ProtegerSePrecisoAsync(passo, versao, sempre: true, parar);
            passo.Etapa("migrando");
            ResultadoDaManutencao r = await RodarAsync(pedido, "migrar", versao, parar, identidade: pedido.Conjunto.Identidade, estruturaAlvo: alvo);
            JsonObject resultado = ComProtecao(ResultadoDe(r), protecao);
            if (!r.Ok)
            {
                throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "a migração falhou")) { Resultado = resultado };
            }

            Mudou?.Invoke();
            return resultado;
        }
    }

    private async Task<JsonObject> BloquearAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        passo.Etapa("bloqueando");
        string motivo = pedido.Motivo is { } m && PedidoDeDados.MotivosDeBloqueio.Contains(m) ? m : "manutencao";
        // Primeiro o bloqueio (nenhuma oferta nova entra), depois a espera pelas que já rodam.
        BloqueioDosDados? antes = _local.Bloquear(pedido.Chave, motivo, pedido.Conjunto.Id, "pedido");
        if (Executando(pedido.Chave))
        {
            int segundos = pedido.AguardarExecucoesS ?? 0;
            if (segundos == 0)
            {
                _local.Voltar(pedido.Chave, antes);
                throw new FalhaDosDados(CodigosDosDados.ExecucaoEmAndamento, "há execução desta automação rodando nesta máquina", recusado: true);
            }

            passo.Etapa("aguardando_execucoes");
            DateTimeOffset ate = _relogio.GetUtcNow().AddSeconds(segundos);
            while (Executando(pedido.Chave) && _relogio.GetUtcNow() < ate)
            {
                await Task.Delay(TimeSpan.FromSeconds(1), _relogio, parar);
            }

            if (Executando(pedido.Chave))
            {
                _local.Voltar(pedido.Chave, antes);
                throw new FalhaDosDados(CodigosDosDados.ExecucaoEmAndamento, $"a execução desta automação não terminou em {segundos} s; o bloqueio foi desfeito");
            }
        }

        _registro.Info("dados.bloqueado", "gravações da automação suspensas nesta máquina", new { chave = pedido.Chave, motivo, passo = pedido.Passo });
        return new JsonObject { ["bloqueio"] = motivo };
    }

    private JsonObject Desbloquear(Passo passo)
    {
        BloqueioDosDados? antes = _local.Desbloquear(passo.Pedido.Chave);
        _registro.Info("dados.desbloqueado", "gravações da automação liberadas nesta máquina",
            new { chave = passo.Pedido.Chave, antes = antes?.Motivo, passo = passo.Pedido.Passo });
        Mudou?.Invoke();
        return new JsonObject { ["bloqueio"] = null };
    }

    private async Task<JsonObject> DescartarAsync(Passo passo)
    {
        passo.Etapa("limpando");
        string operacao = passo.Pedido.OperacaoId;
        if (_remetentes.TryRemove(operacao, out RemetenteDaTransferencia? remetente))
        {
            await remetente.DisposeAsync();
        }

        string pasta = PastaDaTransferencia(operacao);
        if (Directory.Exists(pasta))
        {
            PacotesDeAutomacao.ApagarPasta(pasta);
        }

        _registro.Info("dados.descartado", "arquivos temporários da operação apagados", new { operacao_id = operacao });
        return new JsonObject();
    }

    private async Task<JsonObject> ExportarAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        TransferenciaDoPedido transferencia = pedido.Transferencia!;
        if (transferencia.Validade <= _relogio.GetUtcNow())
        {
            throw new FalhaDosDados(CodigosDosDados.TransferenciaVencida, "a validade da transferência já passou", recusado: true);
        }

        string pasta = PastaDaTransferencia(pedido.OperacaoId);
        string arquivo = Path.Combine(pasta, ArquivoExportado);
        JsonObject? jaExportado = LerAoLado(arquivo);
        long tamanho;
        string sha256;
        JsonObject descricao;
        if (jaExportado is not null && P.Texto(jaExportado, "sha256") is { } shaGuardado && jaExportado["tamanho"] is JsonValue t
            && t.TryGetValue(out long tamanhoGuardado) && File.Exists(arquivo) && new FileInfo(arquivo).Length == tamanhoGuardado)
        {
            // Autorizada de novo (a validade passou): o mesmo arquivo, para quem recebe continuar de onde parou.
            (tamanho, sha256, descricao) = (tamanhoGuardado, shaGuardado, jaExportado);
        }
        else
        {
            VersaoParaManutencao versao = await LocalizarAsync(pedido, parar);
            ExigirRotina(versao, "backup");
            string sid = SidOuRecusa();
            if (_remetentes.TryRemove(pedido.OperacaoId, out RemetenteDaTransferencia? anterior))
            {
                await anterior.DisposeAsync();
            }

            PastaDaConta.Criar(pasta, sid);
            passo.Etapa("exportando");
            ResultadoDaManutencao r = await RodarAsync(pedido, "backup", versao, parar, arquivo: arquivo, identidade: pedido.Conjunto.Identidade);
            if (!r.Ok)
            {
                throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "o backup para exportar falhou")) { Resultado = ResultadoDe(r) };
            }

            string gerado = Dentro(r.Arquivo?.Caminho, pasta) ?? arquivo;
            if (gerado != arquivo)
            {
                File.Move(gerado, arquivo, overwrite: true);
            }

            passo.Etapa("conferindo");
            (tamanho, sha256) = await MedirAsync(arquivo, r.Arquivo, parar);
            descricao = new JsonObject { ["tamanho"] = tamanho, ["sha256"] = sha256, ["estrutura"] = r.Estrutura, ["identidade"] = r.Identidade };
            GravarAoLado(arquivo, descricao);
        }

        if (_remetentes.TryRemove(pedido.OperacaoId, out RemetenteDaTransferencia? aberto))
        {
            await aberto.DisposeAsync();
        }

        var remetente = new RemetenteDaTransferencia(pedido.OperacaoId, transferencia.Token, arquivo, tamanho, sha256, transferencia.Validade,
            _porta, _hostname, _registro, _relogio);
        Ouvindo ouvindo;
        try
        {
            ouvindo = remetente.Abrir();
        }
        catch (FalhaDosDados)
        {
            await remetente.DisposeAsync();
            throw;
        }

        _remetentes[pedido.OperacaoId] = remetente;
        _ = remetente.Terminou.ContinueWith(async _ =>
        {
            if (_remetentes.TryRemove(new KeyValuePair<string, RemetenteDaTransferencia>(pedido.OperacaoId, remetente)))
            {
                await remetente.DisposeAsync();
            }
        }, TaskScheduler.Default);

        var resultado = new JsonObject
        {
            ["arquivo"] = Arquivo(pedido.OperacaoId, tamanho, sha256, null, Inteiro(descricao["estrutura"]), P.Texto(descricao, "identidade")),
            ["ouvindo"] = new JsonObject
            {
                ["enderecos"] = new JsonArray(ouvindo.Enderecos.Select(e => (JsonNode?)e).ToArray()),
                ["porta"] = ouvindo.Porta,
                ["impressao"] = ouvindo.Impressao,
            },
        };
        passo.Etapa("aguardando_destino", resultado: resultado);
        return resultado;
    }

    private async Task<JsonObject> ReceberAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        TransferenciaDoPedido transferencia = pedido.Transferencia!;
        string pasta = PastaDaTransferencia(pedido.OperacaoId);
        if (_rotinas.SidDaConta is { } sid)
        {
            PastaDaConta.Garantir(pasta, sid); // a rotina de restaurar (na conta que executa) lê daqui
        }
        else
        {
            Directory.CreateDirectory(pasta);
        }

        string arquivo = Path.Combine(pasta, ArquivoRecebido);
        passo.Etapa("recebendo", bytes: 0, total: transferencia.Tamanho);
        ResultadoDoRecebimento recebido = await _destinatario.ReceberAsync(pedido.OperacaoId, transferencia, arquivo,
            (bytes, total) => passo.Progresso("recebendo", bytes, total), parar);
        passo.Etapa("conferindo", bytes: recebido.Tamanho, total: recebido.Tamanho);
        GravarAoLado(arquivo, new JsonObject { ["tamanho"] = recebido.Tamanho, ["sha256"] = recebido.Sha256 });
        return new JsonObject
        {
            ["arquivo"] = Arquivo(pedido.OperacaoId, recebido.Tamanho, recebido.Sha256, null, null, null),
            ["retomado_de"] = recebido.RetomadoDe,
        };
    }

    // ------------------------------------------------------------------ as peças dos passos

    private async Task<VersaoParaManutencao> LocalizarAsync(PedidoDeDados pedido, CancellationToken parar)
    {
        return await _versoes.LocalizarAsync(pedido.Chave, pedido.Versao, parar)
               ?? throw new FalhaDosDados(CodigosDosDados.VersaoNaoInstalada,
                   $"a versão {pedido.Versao} de {pedido.Chave} não está instalada nesta máquina (pacote e venv prontos)", recusado: true);
    }

    private static void ExigirRotina(VersaoParaManutencao versao, string acao)
    {
        if (!RotinasDeManutencao.Declara(versao.Descricao, acao))
        {
            throw new FalhaDosDados(CodigosDosDados.RotinaAusente,
                $"a versão não declara a rotina {RotinasDeManutencao.RotinaDa(acao)} em manutencao do automation.yaml", recusado: true);
        }
    }

    private void ExigirSemExecucao(string chave)
    {
        if (Executando(chave))
        {
            throw new FalhaDosDados(CodigosDosDados.ExecucaoEmAndamento,
                "há execução desta automação nesta máquina; bloqueie e espere antes de mexer nos dados", recusado: true);
        }
    }

    private string SidOuRecusa() => _rotinas.SidDaConta
        ?? throw new FalhaDosDados(CodigosDosDados.SemHost, "ninguém entrou no Windows com a conta que executa: as rotinas rodam na sessão dela", recusado: true);

    /// <summary>Enquanto a operação grava nos dados, as ofertas da automação são recusadas (<c>DADOS_BLOQUEADOS</c>).</summary>
    private IDisposable Gravando(string chave, string acao)
    {
        if (!_gravando.TryAdd(chave, acao))
        {
            throw new FalhaDosDados(CodigosDosDados.Bloqueados, "outra operação já grava nos dados desta automação", recusado: true);
        }

        return new Desfazer(() => _gravando.TryRemove(chave, out _));
    }

    /// <summary>
    /// O backup de proteção antes de substituir ou migrar. <paramref name="sempre"/> (migrar): sempre que houver dados.
    /// Senão (restaurar, inicializar): havendo dados, só com <c>substituir</c>; sem ele, <c>DADOS_JA_EXISTEM</c>.
    /// </summary>
    private async Task<JsonObject?> ProtegerSePrecisoAsync(Passo passo, VersaoParaManutencao versao, bool sempre, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        bool? presentes = null;
        if (RotinasDeManutencao.Declara(versao.Descricao, "validar"))
        {
            passo.Etapa("validando");
            ResultadoDaManutencao conferida = await RodarAsync(pedido, "validar", versao, parar);
            presentes = conferida.DadosPresentes;
        }

        if (presentes == false)
        {
            return null;
        }

        if (presentes == true && !sempre && !pedido.Substituir)
        {
            throw new FalhaDosDados(CodigosDosDados.JaExistem,
                "já há dados desta automação nesta máquina; para substituir, peça com substituir (um backup de proteção é feito antes)", recusado: true);
        }

        if (presentes is null && !sempre && !pedido.Substituir)
        {
            return null; // sem como saber: a rotina recusa sozinha se houver dados (sem --substituir)
        }

        if (!RotinasDeManutencao.Declara(versao.Descricao, "backup"))
        {
            throw new FalhaDosDados(CodigosDosDados.RotinaAusente, "sem a rotina de backup não há como proteger os dados antes de substituir ou migrar",
                recusado: true);
        }

        passo.Etapa("protegendo");
        (JsonObject arquivo, _) = await BackupProtegidoAsync(passo, versao, parar);
        return arquivo;
    }

    /// <summary>Backup em <c>backups\&lt;chave&gt;\&lt;id&gt;.backup</c>, medido pelo serviço, com a descrição ao lado.</summary>
    private async Task<(JsonObject Arquivo, ResultadoDaManutencao Rotina)> BackupProtegidoAsync(Passo passo, VersaoParaManutencao versao, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        string pasta = PastaDosBackups(pedido.Chave);
        PastaDaConta.Garantir(pasta, SidOuRecusa());
        string id = NovoId("bkp");
        string arquivo = Path.Combine(pasta, id + ".backup");
        ResultadoDaManutencao r = await RodarAsync(pedido, "backup", versao, parar, arquivo: arquivo, identidade: pedido.Conjunto.Identidade);
        if (!r.Ok)
        {
            throw new FalhaDosDados(r.Codigo ?? CodigosDosDados.RotinaFalhou, Mensagem(r, "o backup falhou")) { Resultado = ResultadoDe(r) };
        }

        string gerado = Dentro(r.Arquivo?.Caminho, pasta) ?? arquivo;
        if (gerado != arquivo && File.Exists(gerado))
        {
            File.Move(gerado, arquivo, overwrite: true);
        }

        (long tamanho, string sha256) = await MedirAsync(arquivo, r.Arquivo, parar);
        GravarAoLado(arquivo, new JsonObject
        {
            ["tamanho"] = tamanho,
            ["sha256"] = sha256,
            ["estrutura"] = r.Estrutura,
            ["identidade"] = r.Identidade,
            ["em"] = Tempo.Formatar(_relogio.GetUtcNow()),
            ["passo"] = pedido.Passo,
        });
        _registro.Info("dados.backup", "backup gravado na área protegida", new { chave = pedido.Chave, id, tamanho, passo = pedido.Passo });
        return (Arquivo(id, tamanho, sha256, arquivo, r.Estrutura, r.Identidade), r);
    }

    /// <summary>O arquivo que o serviço mede (tamanho e SHA-256): o que o SDK contou tem de bater.</summary>
    private static async Task<(long Tamanho, string Sha256)> MedirAsync(string arquivo, ArquivoDaManutencao? contado, CancellationToken parar)
    {
        if (!File.Exists(arquivo))
        {
            throw new FalhaDosDados(CodigosDosDados.RotinaFalhou, "a rotina terminou sem gravar o arquivo do backup");
        }

        long tamanho = new FileInfo(arquivo).Length;
        string sha256 = await DestinatarioDaTransferencia.Sha256Async(arquivo, parar);
        if (contado is not null && (contado.Sha256 != sha256 || contado.Tamanho != tamanho))
        {
            throw new FalhaDosDados(CodigosDosDados.Integridade, "o arquivo do backup não confere com o que a rotina contou (tamanho ou SHA-256)");
        }

        return (tamanho, sha256);
    }

    private sealed record Origem(string Caminho, string? ConferirDepoisCom);

    /// <summary>
    /// De onde vêm os dados de <c>restaurar</c> e <c>testar_backup</c>, conferido antes (o SHA-256 do pedido ou o medido quando
    /// o arquivo foi gerado aqui). Caminho que o serviço não alcança (pasta de rede, só a conta que executa entra): o
    /// SHA-256 do pedido é conferido com o que a rotina mediu. Envio: baixado do Portal e conferido (<see cref="BaixarEnvioAsync"/>).
    /// </summary>
    private async Task<Origem> ResolverOrigemAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        OrigemDoPedido origem = pedido.Origem!;
        if (origem.Tipo == "envio")
        {
            return new Origem(await BaixarEnvioAsync(passo, parar), null);
        }

        passo.Etapa("conferindo");
        string caminho = origem.Tipo switch
        {
            "backup" => Path.Combine(PastaDosBackups(pedido.Chave), NomeSeguro(origem.Id!) + ".backup"),
            "transferencia" => Path.Combine(PastaDaTransferencia(pedido.OperacaoId), ArquivoRecebido),
            _ => origem.Caminho!,
        };

        bool alcanca;
        try
        {
            alcanca = File.Exists(caminho);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            alcanca = false;
        }

        if (!alcanca)
        {
            if (origem.Tipo != "caminho")
            {
                throw new FalhaDosDados(CodigosDosDados.OrigemInacessivel, origem.Tipo == "backup"
                    ? "o backup pedido não está nesta máquina"
                    : "o arquivo da transferência não chegou a esta máquina (falta o receber)", recusado: true);
            }

            _registro.Info("dados.origem_so_da_conta", "o serviço não alcança o caminho da origem; a rotina confere na conta que executa",
                new { chave = pedido.Chave, passo = pedido.Passo, com_sha256 = origem.Sha256 is not null });
            return new Origem(caminho, origem.Sha256);
        }

        string? esperado = origem.Sha256 ?? (origem.Tipo == "caminho" ? null : P.Texto(LerAoLado(caminho), "sha256"));
        if (esperado is not null)
        {
            string medido;
            try
            {
                medido = await DestinatarioDaTransferencia.Sha256Async(caminho, parar);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                throw new FalhaDosDados(CodigosDosDados.OrigemInacessivel, $"não deu para ler a origem para conferir: {ex.Message}", recusado: true);
            }

            if (medido != esperado)
            {
                throw new FalhaDosDados(CodigosDosDados.Integridade, "o arquivo de origem não confere com o SHA-256 esperado; nada foi restaurado",
                    recusado: true);
            }
        }

        return new Origem(caminho, null);
    }

    /// <summary>
    /// Origem <c>envio</c> (ADR-075): o dump que a pessoa escolheu ou arrastou no Portal. Baixa com a sessão do Agent para
    /// <c>transferencias\&lt;operação&gt;\envio.dump</c> (primeiro em <c>.parcial</c>, renomeado no fim), com o espaço livre
    /// conferido antes (a mesma regra do <c>receber</c>) e o tamanho e o SHA-256 do pedido conferidos depois. O arquivo sai
    /// no fim do passo (<see cref="ApagarEnvio"/>); a cópia do Portal, o Portal apaga.
    /// </summary>
    private async Task<string> BaixarEnvioAsync(Passo passo, CancellationToken parar)
    {
        PedidoDeDados pedido = passo.Pedido;
        OrigemDoPedido origem = pedido.Origem!;
        long tamanho = origem.Tamanho!.Value;
        if (_saida is not { Sessao: { } sessao } saida)
        {
            throw new FalhaDosDados(CodigosDosDados.OrigemInacessivel,
                "o Agent está sem sessão com o Portal e não tem como baixar o arquivo enviado: peça o passo de novo com a máquina conectada", recusado: true);
        }

        string pasta = PastaDaTransferencia(pedido.OperacaoId);
        if (_rotinas.SidDaConta is { } sid)
        {
            PastaDaConta.Garantir(pasta, sid); // a rotina de restaurar (na conta que executa) lê daqui
        }
        else
        {
            Directory.CreateDirectory(pasta);
        }

        string arquivo = Path.Combine(pasta, ArquivoEnviado);
        string parcial = arquivo + ".parcial";
        File.Delete(arquivo); // sobra de uma volta que não terminou: baixa de novo
        File.Delete(parcial);
        _destinatario.ConferirEspaco(arquivo, tamanho, 0);

        passo.Etapa("recebendo", bytes: 0, total: tamanho);
        _registro.Info("dados.envio_baixando", "baixando do Portal o arquivo enviado para restaurar",
            new { chave = pedido.Chave, operacao_id = pedido.OperacaoId, passo = pedido.Passo, tamanho });
        string rota = $"{PortalHttps.Base}/dados/operacoes/{Uri.EscapeDataString(pedido.OperacaoId)}/envio";
        bool chegou;
        try
        {
            await using var destino = new FileStream(parcial, FileMode.Create, FileAccess.Write, FileShare.None);
            chegou = await saida.Https.BaixarAsync(rota, sessao, destino, tamanho, parar);
            await destino.FlushAsync(parar);
            destino.Flush(flushToDisk: true);
        }
        catch (PortalInalcancavel ex)
        {
            // O arquivo continua no Portal (só sai depois do restaurar): pedir o passo de novo baixa outra vez.
            throw new FalhaDosDados(CodigosDosDados.OrigemInacessivel,
                $"o download do arquivo enviado pelo Portal não terminou ({ex.Message}); nada foi restaurado: peça o passo de novo");
        }

        if (!chegou)
        {
            throw new FalhaDosDados(CodigosDosDados.OrigemInacessivel,
                "o arquivo enviado pelo Portal não está mais disponível (venceu ou já foi usado): envie o dump de novo na etapa Dados", recusado: true);
        }

        long recebido = new FileInfo(parcial).Length;
        passo.Etapa("conferindo", bytes: recebido, total: tamanho);
        if (recebido != tamanho || await DestinatarioDaTransferencia.Sha256Async(parcial, parar) != origem.Sha256)
        {
            File.Delete(parcial);
            _registro.Aviso("dados.envio_integridade", "o arquivo baixado do Portal não confere com o tamanho e o SHA-256 do pedido; apagado",
                new { chave = pedido.Chave, operacao_id = pedido.OperacaoId, passo = pedido.Passo, tamanho, recebido });
            string nome = origem.Nome is { } n ? $" ({n})" : "";
            throw new FalhaDosDados(CodigosDosDados.Integridade,
                $"o arquivo enviado pelo Portal{nome} não confere com o tamanho e o SHA-256 esperados; foi apagado e nada foi restaurado");
        }

        File.Move(parcial, arquivo, overwrite: true);
        _registro.Info("dados.envio_baixado", "arquivo enviado baixado do Portal e conferido",
            new { chave = pedido.Chave, operacao_id = pedido.OperacaoId, passo = pedido.Passo, tamanho });
        return arquivo;
    }

    /// <summary>
    /// Origem <c>envio</c>: o arquivo baixado do Portal (e o parcial) sai no fim do passo, tenha dado certo ou não; a pasta
    /// da operação sai junto se ficou vazia. Não apagou: fica para o <c>descartar</c> ou para o próximo download da operação.
    /// </summary>
    private void ApagarEnvio(PedidoDeDados pedido)
    {
        if (pedido.Origem?.Tipo != "envio")
        {
            return;
        }

        try
        {
            string pasta = PastaDaTransferencia(pedido.OperacaoId);
            if (!Directory.Exists(pasta))
            {
                return;
            }

            string arquivo = Path.Combine(pasta, ArquivoEnviado);
            File.Delete(arquivo);
            File.Delete(arquivo + ".parcial");
            if (!Directory.EnumerateFileSystemEntries(pasta).Any())
            {
                Directory.Delete(pasta);
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _registro.Aviso("dados.envio_nao_apagado", "o arquivo baixado do Portal não foi apagado no fim do passo",
                new { chave = pedido.Chave, operacao_id = pedido.OperacaoId, passo = pedido.Passo, erro = ex.GetType().Name });
        }
    }

    private static void ConferirDepois(Origem origem, ResultadoDaManutencao r)
    {
        if (origem.ConferirDepoisCom is { } esperado && r.Arquivo?.Sha256 is { } medido && medido != esperado)
        {
            throw new FalhaDosDados(CodigosDosDados.Integridade, "o arquivo de origem não confere com o SHA-256 esperado (medido pela rotina)");
        }
    }

    private async Task<ResultadoDaManutencao> RodarAsync(PedidoDeDados pedido, string acao, VersaoParaManutencao versao, CancellationToken parar,
        string? arquivo = null, string? identidade = null, string? novaIdentidade = null, int? estruturaAlvo = null, bool substituir = false)
    {
        JsonObject? item = ItemDoDesejado(Desejado(), pedido.Chave, pedido.Versao);
        ValoresDoAmbiente? variaveis = null;
        if (AmbienteDaAutomacao.Pede(item) && _saida is { Sessao: { } sessao } saida)
        {
            try
            {
                variaveis = await AmbienteDaAutomacao.PedirAsync(saida.Https, sessao, pedido.Chave, pedido.Versao, "teste", null, parar);
            }
            catch (FalhaDoAmbiente ex)
            {
                throw new FalhaDosDados(CodigosDosDados.RotinaFalhou, $"as variáveis de ambiente da automação não vieram do Portal: {ex.Detalhe}", recusado: true);
            }

            if (variaveis.Faltando.Count > 0)
            {
                throw new FalhaDosDados(CodigosDosDados.RotinaFalhou,
                    $"faltam valores no Portal para {string.Join(", ", variaveis.Faltando)}: preencha em Requisitos da automação", recusado: true);
            }
        }

        var ambiente = new Dictionary<string, string>(AmbienteDosDados(new JsonObject
        {
            ["identidade"] = pedido.Conjunto.Identidade,
            ["estrutura"] = pedido.Conjunto.Estrutura,
        }), StringComparer.Ordinal);
        return await _rotinas.RodarAsync(new PedidoDeManutencao(acao, pedido.Chave, pedido.Versao, versao, arquivo, identidade, novaIdentidade,
            estruturaAlvo, substituir, ambiente, variaveis), parar);
    }

    /// <summary>
    /// O que a conferência diz dos dados: <c>(null, null, ...)</c> se está tudo certo; senão o código e, quando a máquina só
    /// precisa dos dados certos (sem dados, outra identidade, outra estrutura), o motivo do contrato.
    /// </summary>
    internal static (string? Codigo, string? Motivo, string Detalhe) Avaliar(ResultadoDaManutencao r, string esperada, int? estruturaDaVersao)
    {
        if (!r.Ok)
        {
            string codigo = r.Codigo ?? CodigosDosDados.RotinaFalhou;
            return (codigo, codigo switch
            {
                CodigosDosDados.SemDados => ConferenciaDosDados.MotivoSemDados,
                CodigosDosDados.IdentidadeDiferente => ConferenciaDosDados.MotivoIdentidade,
                CodigosDosDados.EstruturaIncompativel or CodigosDosDados.MigracaoPendente => ConferenciaDosDados.MotivoEstrutura,
                _ => null,
            }, Mensagem(r, "a conferência dos dados falhou"));
        }

        if (!r.DadosPresentes)
        {
            return (CodigosDosDados.SemDados, ConferenciaDosDados.MotivoSemDados,
                "ainda não há dados desta automação nesta máquina (inicialize, importe ou receba)");
        }

        if (r.Identidade != esperada)
        {
            return (CodigosDosDados.IdentidadeDiferente, ConferenciaDosDados.MotivoIdentidade,
                $"a identidade dentro dos dados ({r.Identidade ?? "nenhuma"}) não é a esperada ({esperada})");
        }

        if (estruturaDaVersao is { } daVersao && r.Estrutura is { } dosDados && dosDados != daVersao)
        {
            return dosDados > daVersao
                ? (CodigosDosDados.EstruturaIncompativel, ConferenciaDosDados.MotivoEstrutura,
                    $"a estrutura dos dados ({dosDados}) é mais nova que a desta versão ({daVersao}): a versão não roda sobre eles")
                : (CodigosDosDados.MigracaoPendente, ConferenciaDosDados.MotivoEstrutura,
                    $"a estrutura dos dados ({dosDados}) é mais antiga que a desta versão ({daVersao}): falta migrar");
        }

        return (null, null, "");
    }

    private static JsonObject ResultadoDe(ResultadoDaManutencao r)
    {
        var resultado = new JsonObject
        {
            ["identidade"] = r.Identidade,
            ["estrutura"] = r.Estrutura,
            ["dados_presentes"] = r.DadosPresentes,
        };
        if (r.Verificacoes.Count > 0)
        {
            resultado["verificacoes"] = new JsonArray(r.Verificacoes.Select(v =>
            {
                var item = new JsonObject { ["nome"] = v.Nome, ["ok"] = v.Ok };
                if (v.Detalhe is not null)
                {
                    item["detalhe"] = v.Detalhe;
                }

                return (JsonNode?)item;
            }).ToArray());
        }

        return resultado;
    }

    private static JsonObject ComProtecao(JsonObject resultado, JsonObject? protecao)
    {
        if (protecao is not null)
        {
            resultado["protecao"] = protecao;
        }

        return resultado;
    }

    private static JsonObject Arquivo(string id, long tamanho, string sha256, string? local, int? estrutura, string? identidade)
    {
        var arquivo = new JsonObject { ["id"] = id, ["tamanho"] = tamanho, ["sha256"] = sha256 };
        if (local is not null)
        {
            arquivo["local"] = local.Length > 400 ? local[..400] : local;
        }

        arquivo["estrutura"] = estrutura;
        arquivo["identidade"] = identidade;
        return arquivo;
    }

    private static string Mensagem(ResultadoDaManutencao r, string padrao) =>
        string.IsNullOrWhiteSpace(r.Mensagem) ? padrao : RelatorioDaImplantacao.Cortar(r.Mensagem, 500);

    // ------------------------------------------------------------------ andamento

    private JsonObject Andamento(string operacaoId, string passo, string acao, string chave, string conjuntoId, string estado, string? etapa)
    {
        var andamento = new JsonObject
        {
            ["operacao_id"] = operacaoId,
            ["passo"] = passo,
            ["acao"] = acao,
            ["chave"] = chave,
            ["conjunto_id"] = conjuntoId,
            ["estado"] = estado,
        };
        if (etapa is not null)
        {
            andamento["etapa"] = etapa;
        }

        andamento["em"] = Tempo.Formatar(Agora());
        return andamento;
    }

    private JsonObject Final(JsonObject inicio, string estado, string? codigo, string? detalhe, JsonObject? resultado)
    {
        JsonObject final = Andamento(P.Texto(inicio, "operacao_id") ?? "", P.Texto(inicio, "passo") ?? "", P.Texto(inicio, "acao") ?? "",
            P.Texto(inicio, "chave") ?? "", P.Texto(inicio, "conjunto_id") ?? "", estado, "fim");
        final.Remove("em");
        if (detalhe is not null)
        {
            final["detalhe"] = RelatorioDaImplantacao.Cortar(detalhe, 500);
        }

        if (codigo is not null)
        {
            final["codigo"] = codigo;
        }

        if (resultado is not null)
        {
            final["resultado"] = resultado.DeepClone();
        }

        final["em"] = Tempo.Formatar(Agora());
        return final;
    }

    private DateTimeOffset Agora() => _agora?.Invoke() ?? _relogio.GetUtcNow();

    private void Enfileirar(JsonObject andamento)
    {
        if (_enfileirar is { } enfileirar)
        {
            enfileirar(TipoDoAndamento, andamento);
        }
        else
        {
            _registro.Aviso("dados.andamento_sem_fila", "andamento dos dados sem fila de saída (o núcleo ainda não ligou); não enviado",
                new { passo = P.Texto(andamento, "passo"), estado = P.Texto(andamento, "estado") });
        }
    }

    // ------------------------------------------------------------------ utilidades

    internal static JsonObject? ItemDoDesejado(JsonObject? desejado, string chave, string? versao)
    {
        IEnumerable<JsonObject> itens = (desejado?["automations"] as JsonArray ?? []).OfType<JsonObject>()
            .Where(a => P.Texto(a, "kind") == "A" && P.Texto(a, "key") == chave);
        return itens.FirstOrDefault(a => P.Texto(a, "version") == versao) ?? itens.FirstOrDefault();
    }

    /// <summary>Um id do contrato como nome de arquivo (o id pode ter <c>:</c>, que o Windows não aceita).</summary>
    internal static string NomeSeguro(string id) =>
        id.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-' or '.') && !id.EndsWith('.')
            ? id
            : "id-" + Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(id)))[..24];

    private static string NovoId(string prefixo) => $"{prefixo}_{Guid.NewGuid():N}";

    private static string? Dentro(string? caminho, string pasta)
    {
        if (caminho is null)
        {
            return null;
        }

        try
        {
            string cheio = Path.GetFullPath(caminho);
            return cheio.StartsWith(Path.GetFullPath(pasta) + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) ? cheio : null;
        }
        catch (Exception ex) when (ex is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return null;
        }
    }

    private static string AoLado(string arquivo) => Path.ChangeExtension(arquivo, ".json");

    private static JsonObject? LerAoLado(string arquivo)
    {
        try
        {
            string lado = AoLado(arquivo);
            return File.Exists(lado) ? JsonNode.Parse(File.ReadAllText(lado), documentOptions: new JsonDocumentOptions { MaxDepth = 8 }) as JsonObject : null;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            return null;
        }
    }

    private static void GravarAoLado(string arquivo, JsonObject descricao) => ArquivoAtomico.GravarTexto(AoLado(arquivo), descricao.ToJsonString());

    private static int? Inteiro(JsonNode? no) => no is JsonValue v && v.TryGetValue(out int n) ? n : null;

    private sealed class Desfazer(Action acao) : IDisposable
    {
        public void Dispose() => acao();
    }

    /// <summary>Um passo rodando: conta cada etapa nova e o progresso (no máximo a cada <see cref="IntervaloDoProgresso"/>).</summary>
    private sealed class Passo(DadosDasAutomacoes dados, PedidoDeDados pedido)
    {
        private string? _etapa;
        private long _ultimoProgresso = long.MinValue;

        public PedidoDeDados Pedido { get; } = pedido;

        public void Etapa(string etapa, long? bytes = null, long? total = null, JsonObject? resultado = null)
        {
            _etapa = etapa;
            _ultimoProgresso = dados._relogio.GetTimestamp();
            Contar(etapa, bytes, total, resultado);
        }

        public void Progresso(string etapa, long bytes, long total)
        {
            long agora = dados._relogio.GetTimestamp();
            bool fim = bytes >= total;
            if (_etapa == etapa && !fim && dados._relogio.GetElapsedTime(_ultimoProgresso, agora) < IntervaloDoProgresso)
            {
                return;
            }

            _etapa = etapa;
            _ultimoProgresso = agora;
            Contar(etapa, bytes, total, null);
        }

        private void Contar(string etapa, long? bytes, long? total, JsonObject? resultado)
        {
            JsonObject andamento = dados.Andamento(Pedido.OperacaoId, Pedido.Passo, Pedido.Acao, Pedido.Chave, Pedido.Conjunto.Id, "em_andamento", etapa);
            andamento.Remove("em");
            if (bytes is { } b)
            {
                andamento["bytes"] = Math.Max(0, b);
            }

            if (total is { } t)
            {
                andamento["total"] = Math.Max(0, t);
            }

            if (resultado is not null)
            {
                andamento["resultado"] = resultado.DeepClone();
            }

            andamento["em"] = Tempo.Formatar(dados.Agora());
            dados.Enfileirar(andamento);
        }
    }
}
