using System.Net;
using System.Reflection;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Comandos;
using Biason.Agent.Core.Conexao;
using Biason.Agent.Core.Dados;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Identidade;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Inventario;
using Biason.Agent.Core.Portal;
using Biason.Agent.Core.Protocolo;
using Biason.Agent.Core.Requisitos;
using Biason.Agent.Core.Status;
using Biason.Agent.Core.Versoes;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core;

/// <summary>
/// O núcleo do Agent (plano, seções 4 e 6). Uma volta do laço: identidade → cadastro (pendente até o administrador
/// aprovar) → sessão por desafio assinado → WebSocket → <c>agent.connect</c> → sinal de vida, capacidades, fila de saída e
/// comandos, até a conexão cair. Cada queda tem a sua espera (<c>contracts/protocol/v1/close-codes.json</c>).
/// </summary>
public sealed class Nucleo
{
    /// <summary>Uma mensagem da fila sem <c>portal.ack</c> é mandada de novo (mesmo id) depois disto.</summary>
    public static readonly TimeSpan ReenvioSemAck = TimeSpan.FromSeconds(30);

    /// <summary>Depois desta tolerância, o <c>sent_at</c> passa a seguir o relógio do Portal.</summary>
    public static readonly TimeSpan ToleranciaDoRelogio = TimeSpan.FromSeconds(5);

    public static readonly TimeSpan IntervaloDoVivo = TimeSpan.FromSeconds(15);

    /// <summary>Fase 3: o inventário vai na conexão e de novo depois disto, mesmo sem pedido.</summary>
    public static readonly TimeSpan IntervaloDoInventario = TimeSpan.FromHours(6);

    /// <summary>Pedidos de inventário que chegam juntos (revisão nova, cada versão preparada) viram um só.</summary>
    public static readonly TimeSpan JuntarPedidosDeInventario = TimeSpan.FromSeconds(15);

    public static readonly string Versao = LerVersao();

    private readonly Configuracao _config;
    private readonly TimeProvider _relogio;
    private readonly Registro _registro;
    private readonly StatusPublico _status;
    private readonly string _instancia = P.NovaInstancia();
    private readonly string _agenteHttp = $"PortalBiason/{Versao}";
    private readonly DateTimeOffset _iniciadoEm;
    private readonly EsperaCrescente _esperaDeRede = new(TimeSpan.FromSeconds(2), TimeSpan.FromMinutes(5));
    private readonly EsperaCrescente _esperaDaAprovacao = new(TimeSpan.FromSeconds(5), TimeSpan.FromMinutes(1));

    /// <summary>Sessão recusada pelo WebSocket ou conexão fechada pelo Portal: abre outra logo, mas não em laço de 1 s.</summary>
    private readonly EsperaCrescente _esperaDaSessao = new(TimeSpan.FromSeconds(1), TimeSpan.FromMinutes(2));
    private readonly Lock _travaDoAcordar = new();
    private CancellationTokenSource _acordar = new();
    private volatile bool _recadastrar;
    private readonly Atualizador _atualizador;
    private readonly RecursosDoPortal _recursos;
    private readonly ColetorDoInventario _inventario;
    private readonly SemaphoreSlim _pedidoDeInventario = new(0);
    private readonly GerenteDeExecucoes? _gerente;
    private readonly ServidorDaJanela? _janela;
    private readonly DadosDasAutomacoes _dados;
    private SaidaDoNucleo? _saida;
    private TimeSpan _diferencaDoRelogio = TimeSpan.Zero;
    private CancellationTokenSource? _encerrar;
    private int _codigoDeSaida;

    /// <param name="lancador">O host de sessão (Fase 5). Sem ele, o Agent não executa automações e recusa as ofertas.</param>
    /// <param name="janela">O pipe da janela (Fase 5b): o Rodar das pastas locais.</param>
    public Nucleo(Configuracao config, TimeProvider relogio, Registro registro, ILancador? lancador = null, IJanelaLocal? janela = null)
    {
        _config = config;
        _relogio = relogio;
        _registro = registro;
        _janela = janela as ServidorDaJanela;
        _iniciadoEm = relogio.GetUtcNow();
        _status = new StatusPublico(config.PastaDoStatus, relogio, Versao, config.Portal);
        var pacotes = new PacotesDeAutomacao(config, relogio, registro);
        var python = new AmbientesPython(pacotes, registro);
        // Fase 3: o inventário (agent.profile.updated) e a conferência dos requisitos antes de preparar usam o mesmo.
        _inventario = new ColetorDoInventario(new FonteDoWindows(), config.PastaDeDados, config.Hostname, relogio, AgoraNoPortal, registro);
        var conferencia = new ConferenciaDosRequisitos(() => _inventario.Recente(ColetorDoInventario.IdadeParaConferir));
        // Fase 4: a implantação (configuração, testes de prontidão na conta que executa, registro das versões disponíveis).
        var implantacao = new PecasDaImplantacao(
            new ConfiguracoesDasAutomacoes(config.PastaDeDados, registro),
            new VersoesDisponiveis(config.PastaDoEstado, registro),
            new TestesDeProntidao(lancador, config.PastaDeDados, registro, relogio));
        // Agent 0.5.0 (contracts/dados/v1): os dados das automações (passos do Portal, bloqueios, transferência entre Agents).
        _dados = new DadosDasAutomacoes(config, new RegistroDosDados(config.PastaDoEstado, registro, relogio),
            new RotinasDeManutencao(lancador, config.PastaDeDados, registro, relogio), new VersoesInstaladas(pacotes, python, () => _saida),
            registro, relogio);
        var preparo = new PreparoAntecipado(pacotes, python, registro, relogio, conferencia, implantacao) { Preparou = PedirInventario, Dados = _dados };
        _recursos = new RecursosDoPortal(config.PastaDoEstado);
        _atualizador = new Atualizador(config, registro, relogio, Versao, preparo, _recursos)
        {
            RevisaoNova = PedirInventario,
            EstadoDesejadoNovo = _dados.AplicarEstadoDesejado,
        };
        _dados.Desejado = _atualizador.Desejado;
        _dados.Mudou = _atualizador.Acordar;
        preparo.Atualizando = () => _atualizador.Atualizando;
        if (lancador is not null)
        {
            _gerente = new GerenteDeExecucoes(lancador, pacotes, config, registro, relogio, () => _atualizador.Atualizando, janela, python)
            {
                ConferirVersao = oferta => preparo.ConferirExecucao(oferta, _atualizador.Desejado(), _recursos.ComImplantacao),
                Testando = () => preparo.Testando,
                // Agent 0.5.0: só pede as variáveis ao Portal quando o estado desejado diz que a versão tem (Portal que entende).
                PedeAmbiente = oferta => AmbienteDaAutomacao.Pede((_atualizador.Desejado()?["automations"] as JsonArray)?.OfType<JsonObject>()
                    .FirstOrDefault(a => P.Texto(a, "kind") == "A"
                                         && P.Texto(a, "key") == P.Texto(oferta["automation"], "key")
                                         && P.Texto(a, "version") == P.Texto(oferta["automation"], "version"))),
                ConferirDados = oferta => _dados.ConferirOferta(oferta, _atualizador.Desejado()),
                AmbienteDosDados = oferta => P.Texto(oferta["automation"], "key") is { } chave
                    ? DadosDasAutomacoes.AmbienteDosDados(DadosDasAutomacoes.ItemDoDesejado(_atualizador.Desejado(), chave,
                        P.Texto(oferta["automation"], "version"))?["dados"])
                    : null,
            };
            _dados.Executando = _gerente.Executa;
            _atualizador.MaquinaOcupada = () => _gerente.Executando;
            preparo.MaquinaOcupada = () => _gerente.Executando;
        }
    }

    public string Instancia => _instancia;

    private DateTimeOffset AgoraNoPortal() => _relogio.GetUtcNow() + _diferencaDoRelogio;

    /// <summary>0 quando o serviço pede para parar; <see cref="CodigosDeSaida.TrocarDeVersao"/> quando há versão nova pronta.</summary>
    public async Task<int> ExecutarAsync(CancellationToken pararDeFora)
    {
        // A troca de versão também encerra o laço: o núcleo sai e o vigia sobe a versão nova.
        using var encerrar = CancellationTokenSource.CreateLinkedTokenSource(pararDeFora);
        _encerrar = encerrar;
        CancellationToken parar = encerrar.Token;
        _registro.Importante(Nivel.Info, 1000, "nucleo.iniciado", $"Portal Biason {Versao} iniciado", new { instancia = _instancia });
        _status.Mudar(Situacao.Iniciando, "Iniciando", d =>
        {
            d.NomeDaMaquina = _config.NomeDaMaquina;
            d.Instancia = _instancia;
        });
        Task vivo = ManterVivoAsync(parar);
        IdentidadeLocal? identidade = null;
        try
        {
            // Não é "using": o cadastro de novo (pedido na janela) troca a identidade inteira.
            identidade = IdentidadeLocal.CarregarOuCriar(_config.PastaDoEstado, _config.Identidade, _registro);
            using FilaLocal fila = new(_config.PastaDoEstado, _relogio);
            using ConfiancaTls confianca = ConfiancaTls.LerArquivo(_config.ArquivoDaCa);
            using PortalHttps portal = new(_config.Portal, confianca, _agenteHttp, _config.CabecalhoXForwardedFor);
            var rotas = new RotasDoCadastro(portal);
            var leitura = _janela is null ? null : new LeituraDaJanela(
                fila, portal.PostarComSessaoAsync, _relogio, () => identidade?.Estado.Cadastro?.AgentId,
                (id, sid, operador) => _gerente?.PararLocal(id, sid, operador) ?? "indisponivel",
                Path.Combine(_config.PastaDeDados, "automacoes"))
            {
                PedirCadastroDeNovo = PedirCadastroDeNovo,
            };
            _saida = new SaidaDoNucleo(fila, portal, AgoraNoPortal, _relogio) { LeituraDaJanela = leitura };
            if (_janela is not null)
            {
                _janela.Leitura = leitura;
            }
            _gerente?.Ligar(_saida);
            _dados.Ligar(_saida);
            MostrarIdentidade(identidade);

            while (!parar.IsCancellationRequested)
            {
                if (_recadastrar)
                {
                    // A situação muda antes de soltar o pedido: um segundo clique já não troca a chave de novo.
                    _status.Mudar(Situacao.Cadastrando, "Pedindo o cadastro de novo ao Portal");
                    _recadastrar = false;
                    identidade = identidade.Recriar(_config.Identidade, _registro);
                    MostrarIdentidade(identidade);
                }

                TimeSpan espera;
                try
                {
                    espera = await UmaVoltaAsync(identidade, rotas, portal, fila, parar);
                }
                catch (OperationCanceledException) when (parar.IsCancellationRequested)
                {
                    break;
                }
                catch (PortalInalcancavel ex)
                {
                    espera = _esperaDeRede.Proxima();
                    Falha(Situacao.SemConexao, "portal.inalcancavel", "Sem conexão com o Portal", ex.Message, espera: espera);
                }
                catch (RecusaDoPortal ex)
                {
                    espera = TratarRecusa(identidade, ex);
                }

                await EsperarOuAcordarAsync(espera, parar);
            }

            if (_codigoDeSaida == CodigosDeSaida.TrocarDeVersao)
            {
                _status.Mudar(Situacao.Atualizando, $"Atualizando para a versão {_atualizador.VersaoEmPreparo}", d => d.ConectadoDesde = null);
            }
            else
            {
                _status.Mudar(Situacao.Parado, "Parado: o serviço pediu para o núcleo encerrar", d => d.ConectadoDesde = null);
            }

            return _codigoDeSaida;
        }
        finally
        {
            await _dados.PararAsync(); // fecha as portas de transferência antes de a fila fechar
            identidade?.Dispose();
            await Silenciar(vivo);
            _registro.Info("nucleo.parado", "núcleo parado");
        }
    }

    /// <summary>
    /// A janela da máquina pediu outro cadastro (botão "Pedir cadastro de novo"). Só vale revogado ou recusado: a volta
    /// seguinte apaga a chave, cria outra e pede o cadastro (mesma instalação).
    /// </summary>
    public string PedirCadastroDeNovo()
    {
        if (_status.Atual is not (Situacao.Revogado or Situacao.Recusado))
        {
            return "indisponivel";
        }

        _registro.Info("cadastro.de_novo", "a janela pediu outro cadastro");
        _recadastrar = true;
        lock (_travaDoAcordar)
        {
            _acordar.Cancel();
        }

        return "pedido";
    }

    private void MostrarIdentidade(IdentidadeLocal identidade)
    {
        _status.Ajustar(d =>
        {
            d.CodigoDeConferencia = identidade.Chave.CodigoDeConferencia;
            d.Identidade = identidade.Chave.NoTpm ? "forte" : "fraca";
            d.AgentId = identidade.Estado.Cadastro?.AgentId;
            d.MachineId = identidade.Estado.Cadastro?.MachineId;
        });
    }

    /// <summary>A espera entre voltas, que o "Pedir cadastro de novo" da janela interrompe.</summary>
    private async Task EsperarOuAcordarAsync(TimeSpan espera, CancellationToken parar)
    {
        CancellationTokenSource acordar;
        lock (_travaDoAcordar)
        {
            acordar = _acordar;
        }

        using (var junto = CancellationTokenSource.CreateLinkedTokenSource(parar, acordar.Token))
        {
            await EsperarAsync(espera, junto.Token);
        }

        lock (_travaDoAcordar)
        {
            if (_acordar.IsCancellationRequested)
            {
                _acordar.Dispose();
                _acordar = new CancellationTokenSource();
            }
        }
    }

    private async Task<TimeSpan> UmaVoltaAsync(
        IdentidadeLocal identidade,
        RotasDoCadastro rotas,
        PortalHttps portal,
        FilaLocal fila,
        CancellationToken parar)
    {
        if (identidade.Estado.Cadastro is null)
        {
            _status.Mudar(Situacao.Cadastrando, "Pedindo o cadastro ao Portal");
            Cadastro cadastro = await rotas.CadastrarAsync(identidade, _config.NomeDaMaquina, _config.Hostname, Versao, parar);
            identidade.GuardarCadastro(cadastro);
            string codigo = identidade.Chave.CodigoDeConferencia;
            _status.Mudar(Situacao.Pendente, $"Aguardando aprovação no Portal, em Máquinas. Código de conferência: {codigo}", d => d.AgentId = cadastro.AgentId);
            _registro.Importante(
                Nivel.Info,
                1001,
                "cadastro.pendente",
                $"Cadastro pedido ao Portal. Aprove em Máquinas com o código de conferência {codigo}.",
                new { agent_id = cadastro.AgentId, enrollment_id = cadastro.EnrollmentId, codigo });
        }

        string agentId = identidade.Estado.Cadastro!.AgentId;
        Sessao sessao = await rotas.AbrirSessaoAsync(identidade, agentId, _instancia, parar);
        switch (sessao.Situacao)
        {
            case SituacaoDaSessao.Pendente:
                string codigo = identidade.Chave.CodigoDeConferencia;
                MudarSeDiferente(Situacao.Pendente, $"Aguardando aprovação no Portal, em Máquinas. Código de conferência: {codigo}");
                return _esperaDaAprovacao.Proxima();
            case SituacaoDaSessao.Recusada:
                MudarSeDiferente(Situacao.Recusado, "O cadastro foi recusado no Portal. Para tentar de novo, use Pedir cadastro de novo na janela do Portal Biason.", 1003);
                return TimeSpan.FromMinutes(15);
            case SituacaoDaSessao.Quarentena:
                MudarSeDiferente(Situacao.Quarentena, "Em quarentena no Portal: sem trabalho até o administrador decidir.", 1003);
                return TimeSpan.FromMinutes(5);
            case SituacaoDaSessao.Revogada:
                MudarSeDiferente(Situacao.Revogado, "Revogado no Portal: este Agent não conecta mais. Para cadastrar esta máquina de novo, use Pedir cadastro de novo na janela do Portal Biason.", 1003);
                return TimeSpan.FromMinutes(15);
            case SituacaoDaSessao.Desabilitada:
                MudarSeDiferente(Situacao.Desabilitado, "Desabilitado no Portal: sem trabalho até alguém habilitar este Agent em Máquinas.", 1003);
                return _esperaDaAprovacao.Proxima();
        }

        _esperaDaAprovacao.Zerar();
        if (sessao.MachineId != identidade.Estado.Cadastro.MachineId)
        {
            identidade.GuardarCadastro(identidade.Estado.Cadastro with { MachineId = sessao.MachineId });
        }

        _status.Ajustar(d => d.MachineId = sessao.MachineId);
        return await TrabalharAsync(identidade, rotas, portal, fila, sessao, parar);
    }

    private TimeSpan TratarRecusa(IdentidadeLocal identidade, RecusaDoPortal recusa)
    {
        if (recusa.Status == HttpStatusCode.TooManyRequests)
        {
            TimeSpan espera = TimeSpan.FromMinutes(1) + _esperaDeRede.Proxima();
            Falha(Situacao.SemConexao, "portal.limite", "O Portal pediu para esperar", recusa.Message, espera: espera);
            return espera;
        }

        if ((int)recusa.Status >= 500)
        {
            // 502/503/504: o Portal (ou o nginx na frente dele) está fora do ar ou reiniciando. É falta de conexão, não
            // recusa: tenta de novo com a espera de rede, sem os 15 minutos.
            TimeSpan espera = _esperaDeRede.Proxima();
            Falha(Situacao.SemConexao, "portal.indisponivel", $"O Portal está indisponível (HTTP {(int)recusa.Status})", recusa.Message, espera: espera);
            return espera;
        }

        if (recusa.Status == HttpStatusCode.Unauthorized && recusa.Rota.StartsWith("session", StringComparison.Ordinal))
        {
            // O Portal não reconhece mais o pedido (venceu sem decisão, ou foi apagado): pede de novo, com a mesma chave.
            _registro.Aviso("cadastro.nao_reconhecido", "o Portal não reconheceu o cadastro; pedindo de novo", new { rota = recusa.Rota });
            identidade.GuardarCadastro(null);
            return _esperaDeRede.Proxima();
        }

        // 422 no cadastro (chave já de outro Agent, código que não bate) ou outra recusa: só uma pessoa resolve.
        TimeSpan longa = TimeSpan.FromMinutes(15);
        Falha(Situacao.Erro, "portal.recusou", $"O Portal recusou o pedido ({recusa.Message}); nova tentativa em 15 min", recusa.Message, 1010);
        return longa;
    }

    private async Task<TimeSpan> TrabalharAsync(
        IdentidadeLocal identidade,
        RotasDoCadastro rotas,
        PortalHttps portal,
        FilaLocal fila,
        Sessao sessao,
        CancellationToken parar)
    {
        string agentId = sessao.AgentId;
        MudarSeDiferente(Situacao.Conectando, "Conectando ao Portal");
        ConexaoComPortal conexao;
        try
        {
            conexao = await ConexaoComPortal.AbrirAsync(portal, sessao.Token!, _agenteHttp, parar);
        }
        catch (ConexaoRecusada ex) when (ex.Status == HttpStatusCode.Unauthorized)
        {
            // Espera crescente: um Portal antigo entrega sessão ao Agent desabilitado e recusa a conexão logo depois.
            TimeSpan espera = _esperaDaSessao.Proxima();
            _registro.Aviso("conexao.sessao_recusada", "o WebSocket recusou a sessão; abrindo outra", new { espera_s = (int)espera.TotalSeconds });
            return espera;
        }
        catch (ConexaoRecusada ex)
        {
            TimeSpan espera = _esperaDeRede.Proxima();
            Falha(Situacao.SemConexao, "conexao.recusada", "O Portal não aceitou a conexão", ex.Message, espera: espera);
            return espera;
        }

        await using (conexao)
        {
            using var fim = CancellationTokenSource.CreateLinkedTokenSource(parar);
            var contexto = new ContextoDaConexao(conexao, agentId, fila, fim.Token) { Token = sessao.Token };
            var tratador = new TratadorDeComandos(fila, AgoraNoPortal, () => Capacidades(identidade), _atualizador, _gerente, PedirInventario, _dados);
            _saida?.Conectar(contexto.Avisar, () => contexto.Token);
            Task leitura = LerAsync(contexto, tratador);

            JsonObject? conectado = await ApresentarAsync(contexto);
            if (conectado is null)
            {
                fim.Cancel();
                await conexao.FecharAsync(CodigosDeFechamento.Normal, "sem resposta ao agent.connect", CancellationToken.None);
                await Silenciar(leitura);
                if (contexto.ErroDoHandshake == "PROTOCOL_VERSION_UNSUPPORTED")
                {
                    MudarSeDiferente(Situacao.ProtocoloIncompativel, "O Portal não fala o protocolo desta versão do Agent.", 1005);
                    return TimeSpan.FromHours(1);
                }

                TimeSpan espera = _esperaDeRede.Proxima();
                Falha(Situacao.SemConexao, "conexao.sem_handshake", "O Portal não confirmou a conexão", contexto.ErroDoHandshake, espera: espera);
                return espera;
            }

            DateTimeOffset conectadoEm = _relogio.GetUtcNow();
            int intervalo = Math.Max(5, conectado["heartbeat_interval_seconds"]?.GetValue<int>() ?? 30);
            _status.Mudar(Situacao.Conectado, "Conectado ao Portal", d =>
            {
                d.ConectadoDesde = Tempo.Formatar(conectadoEm);
                d.UltimaFalha = null;
                d.AgentId = agentId;
            });
            _registro.Importante(Nivel.Info, 1002, "conexao.conectado", "Conectado ao Portal", new { agent_id = agentId, instancia = _instancia, intervalo });
            MarcarConectou(conectadoEm);

            fila.Enfileirar("agent.capabilities.updated", Capacidades(identidade));
            contexto.Avisar();

            Task batidas = BaterAsync(contexto, TimeSpan.FromSeconds(intervalo), identidade);
            Task envio = EsvaziarFilaAsync(contexto);
            Task renovacao = RenovarSessaoAsync(identidade, rotas, agentId, sessao, contexto);
            Task atualizacao = AtualizarAsync(contexto, portal);
            Task inventario = MandarInventarioAsync(contexto);
            await Task.WhenAny(leitura, batidas, envio, renovacao, atualizacao, inventario);
            fim.Cancel();
            _saida?.Desconectar();
            await Silenciar(leitura, batidas, envio, renovacao, atualizacao, inventario);

            if (_relogio.GetUtcNow() - conectadoEm > TimeSpan.FromMinutes(1))
            {
                _esperaDeRede.Zerar();
                _esperaDaSessao.Zerar();
            }

            _status.Ajustar(d => d.ConectadoDesde = null);
            return parar.IsCancellationRequested ? TimeSpan.Zero : Desfecho(conexao.CodigoDeFechamento, contexto.MotivoDoDesligamento, contexto.ReconectarDepois);
        }
    }

    /// <summary>Manda <c>agent.connect</c> e espera <c>agent.connected</c> (ou <c>portal.error</c>) com a correlação.</summary>
    private async Task<JsonObject?> ApresentarAsync(ContextoDaConexao contexto)
    {
        var payload = new JsonObject
        {
            ["agent_version"] = Versao,
            ["supported_protocol_versions"] = new JsonArray(P.Versao),
            ["started_at"] = Tempo.Formatar(_iniciadoEm),
            ["machine_name"] = _config.NomeDaMaquina,
            ["hostname"] = _config.Hostname,
            ["desired_state_revision_applied"] = _atualizador.RevisaoAplicada,
        };
        try
        {
            await EnviarAsync(contexto, "agent.connect", payload, contexto.IdDoConnect);
            JsonObject resposta = await contexto.Handshake.Task.WaitAsync(P.EsperaDoHandshake, contexto.Fim);
            if (P.Texto(resposta, "message_type") != "agent.connected" || resposta["payload"] is not JsonObject conectado)
            {
                contexto.ErroDoHandshake = P.Texto(resposta["payload"], "code") ?? "resposta inesperada";
                return null;
            }

            if (Tempo.Ler(P.Texto(conectado, "portal_time")) is { } horaDoPortal)
            {
                TimeSpan diferenca = horaDoPortal - _relogio.GetUtcNow();
                _diferencaDoRelogio = diferenca.Duration() > ToleranciaDoRelogio ? diferenca : TimeSpan.Zero;
            }

            return conectado;
        }
        catch (TimeoutException)
        {
            contexto.ErroDoHandshake = "tempo esgotado";
            return null;
        }
        catch (Exception ex) when (ex is System.Net.WebSockets.WebSocketException or OperationCanceledException)
        {
            contexto.ErroDoHandshake = ex.GetType().Name;
            return null;
        }
    }

    private async Task LerAsync(ContextoDaConexao contexto, TratadorDeComandos tratador)
    {
        while (!contexto.Fim.IsCancellationRequested)
        {
            string? texto = await contexto.Conexao.ReceberAsync(contexto.Fim);
            if (texto is null)
            {
                return;
            }

            if (texto.Length == 0)
            {
                _registro.Aviso("conexao.binario", "o Portal mandou um quadro binário (ignorado)", new { contexto.AgentId });
                continue;
            }

            JsonObject? mensagem;
            try
            {
                mensagem = JsonNode.Parse(texto, documentOptions: new JsonDocumentOptions { MaxDepth = 64 }) as JsonObject;
            }
            catch (JsonException)
            {
                mensagem = null;
            }

            if (mensagem is null)
            {
                _registro.Aviso("conexao.invalida", "o Portal mandou algo que não é um objeto JSON (ignorado)", new { tamanho = texto.Length });
                continue;
            }

            await TratarMensagemAsync(contexto, tratador, mensagem);
        }
    }

    private async Task TratarMensagemAsync(ContextoDaConexao contexto, TratadorDeComandos tratador, JsonObject mensagem)
    {
        string tipo = P.Texto(mensagem, "message_type") ?? "";
        string? correlacao = P.Texto(mensagem, "correlation_id");
        JsonObject? payload = mensagem["payload"] as JsonObject;
        switch (tipo)
        {
            case "agent.connected":
            case "portal.error" when correlacao == contexto.IdDoConnect:
                contexto.Handshake.TrySetResult(mensagem);
                return;
            case "portal.ack":
                if (P.Texto(payload, "message_id") is { } confirmada)
                {
                    if (contexto.Fila.Confirmar(confirmada))
                    {
                        _status.Ajustar(d => d.MensagensNaFila = contexto.Fila.Pendentes().Count);
                    }

                    if (payload is not null)
                    {
                        _saida?.Confirmada(confirmada, payload);
                    }
                }

                return;
            case "portal.error":
                TratarErro(contexto, correlacao, payload);
                return;
            case "portal.disconnect":
                contexto.MotivoDoDesligamento = P.Texto(payload, "reason");
                contexto.ReconectarDepois = payload?["reconnect_after_seconds"] is JsonValue segundos && segundos.TryGetValue(out int s)
                    ? TimeSpan.FromSeconds(s)
                    : null;
                _registro.Aviso("conexao.desligada_pelo_portal", "o Portal avisou que vai fechar a conexão", new { motivo = contexto.MotivoDoDesligamento });
                return;
        }

        if (!P.Comandos.Contains(tipo))
        {
            _registro.Aviso("conexao.tipo_desconhecido", "mensagem do Portal de tipo desconhecido (ignorada)", new { tipo });
            return;
        }

        ResultadoDoComando resultado = tratador.Tratar(mensagem);
        if (resultado.Ack is null)
        {
            _registro.Aviso("comando.sem_bloco", "comando sem o bloco command (sem como confirmar)", new { tipo });
            return;
        }

        if (!resultado.Repetido)
        {
            _registro.Info("comando.recebido", "comando do Portal", new { tipo, status = P.Texto(resultado.Ack.Payload, "status") });
        }

        foreach ((string tipoDaFila, JsonObject payloadDaFila) in resultado.ParaAFila)
        {
            contexto.Fila.Enfileirar(tipoDaFila, payloadDaFila);
        }

        if (resultado.ParaAFila.Count > 0)
        {
            contexto.Avisar();
        }

        try
        {
            JsonNode ack = resultado.Ack.Payload.DeepClone();
            await EnviarAsync(contexto, "agent.command.ack", ack, resultado.Ack.MessageId);
        }
        catch (Exception ex) when (ex is System.Net.WebSockets.WebSocketException or OperationCanceledException)
        {
            // A conexão caiu no meio: o Portal reenvia o comando na próxima e recebe o mesmo ack.
        }
    }

    private void TratarErro(ContextoDaConexao contexto, string? correlacao, JsonObject? erro)
    {
        string codigo = P.Texto(erro, "code") ?? "desconhecido";
        bool repetivel = erro?["retryable"] is JsonValue valor && valor.TryGetValue(out bool r) && r;
        string? tipo = correlacao is null ? null : contexto.Fila.TipoDa(correlacao);
        string? detalhe = P.Texto(erro, "message");
        _registro.Aviso(
            "portal.erro",
            $"o Portal recusou a mensagem {tipo ?? "(fora da fila)"} ({codigo}){(repetivel ? "; vai ser reenviada" : "")}",
            new { tipo, message_id = correlacao, codigo, detalhe, repetivel });
        if (correlacao is not null && !repetivel)
        {
            contexto.Fila.PorEmQuarentena(correlacao, codigo);
            _saida?.Recusada(correlacao, codigo, P.Texto(erro, "message") ?? codigo);
        }
    }

    private async Task BaterAsync(ContextoDaConexao contexto, TimeSpan intervalo, IdentidadeLocal identidade)
    {
        using var relogio = new PeriodicTimer(intervalo, _relogio);
        bool? podiaExecutar = _gerente?.PodeExecutar;
        do
        {
            if (_gerente is not null && _gerente.PodeExecutar != podiaExecutar)
            {
                // O host de sessão entrou ou saiu: o Portal precisa saber antes de oferecer trabalho.
                podiaExecutar = _gerente.PodeExecutar;
                contexto.Fila.Enfileirar("agent.capabilities.updated", Capacidades(identidade));
                contexto.Avisar();
                if (podiaExecutar == true)
                {
                    _atualizador.Acordar(); // Fase 4: os testes de prontidão que esperavam alguém entrar no Windows rodam agora
                }
            }

            JsonObject sinal = Presenca.SinalDeVida(AgoraNoPortal(), Versao, _relogio.GetUtcNow() - _iniciadoEm, _config.PastaDeDados,
                _atualizador.RevisaoAplicada, _gerente);
            await EnviarAsync(contexto, "agent.heartbeat", sinal, P.NovoMessageId());
            _status.Ajustar(d => d.UltimoSinal = Tempo.Formatar(_relogio.GetUtcNow()));
        }
        while (await relogio.WaitForNextTickAsync(contexto.Fim));
    }

    /// <summary>
    /// Manda o que está na fila, na ordem, com o mesmo <c>message_id</c> de sempre. Na primeira volta de cada conexão manda
    /// tudo; depois, só o que ficou sem <c>portal.ack</c> por <see cref="ReenvioSemAck"/>.
    /// </summary>
    private async Task EsvaziarFilaAsync(ContextoDaConexao contexto)
    {
        bool primeira = true;
        while (!contexto.Fim.IsCancellationRequested)
        {
            DateTimeOffset agora = _relogio.GetUtcNow();
            IReadOnlyList<MensagemNaFila> pendentes = contexto.Fila.Pendentes();
            foreach (MensagemNaFila mensagem in pendentes)
            {
                bool recente = mensagem.UltimoEnvio is { } ultimo && agora - ultimo < ReenvioSemAck;
                if (!primeira && recente)
                {
                    continue;
                }

                if (await EnviarAsync(contexto, mensagem.Tipo, mensagem.Payload.DeepClone(), mensagem.MessageId))
                {
                    contexto.Fila.MarcarEnvio(mensagem.MessageId);
                }
                else
                {
                    contexto.Fila.PorEmQuarentena(mensagem.MessageId, "grande_demais");
                }
            }

            primeira = false;
            _status.Ajustar(d => d.MensagensNaFila = pendentes.Count);
            await contexto.EsperarAvisoAsync(TimeSpan.FromSeconds(5));
        }
    }

    /// <summary>Abre outra sessão (mesma instância) antes de esta vencer: o WebSocket aberto continua.</summary>
    private async Task RenovarSessaoAsync(IdentidadeLocal identidade, RotasDoCadastro rotas, string agentId, Sessao sessao, ContextoDaConexao contexto)
    {
        CancellationToken fim = contexto.Fim;
        DateTimeOffset validaAte = sessao.ValidaAte ?? _relogio.GetUtcNow().AddMinutes(10);
        while (!fim.IsCancellationRequested)
        {
            TimeSpan ate = validaAte - TimeSpan.FromMinutes(2) - _relogio.GetUtcNow();
            await Task.Delay(ate < TimeSpan.FromSeconds(30) ? TimeSpan.FromSeconds(30) : ate, _relogio, fim);
            try
            {
                Sessao nova = await rotas.AbrirSessaoAsync(identidade, agentId, _instancia, fim);
                if (nova.Situacao == SituacaoDaSessao.Aprovada && nova.ValidaAte is { } fimDaNova)
                {
                    validaAte = fimDaNova;
                    contexto.Token = nova.Token ?? contexto.Token;
                    _registro.Info("sessao.renovada", "sessão renovada");
                }
                else
                {
                    _registro.Aviso("sessao.nao_renovada", "a renovação não trouxe sessão aprovada", new { situacao = nova.Situacao.ToString() });
                    validaAte = _relogio.GetUtcNow().AddMinutes(3);
                }
            }
            catch (Exception ex) when (ex is PortalInalcancavel or RecusaDoPortal)
            {
                _registro.Aviso("sessao.renovacao_falhou", "não deu para renovar a sessão agora", new { erro = ex.Message });
                validaAte = _relogio.GetUtcNow().AddMinutes(3);
            }
        }
    }

    /// <summary>Monta o envelope, confere o tamanho do tipo e manda. <c>false</c> se passou do limite (não manda).</summary>
    private async Task<bool> EnviarAsync(ContextoDaConexao contexto, string tipo, JsonNode payload, string messageId)
    {
        JsonObject envelope = P.Envelope(tipo, payload, messageId, Tempo.Formatar(AgoraNoPortal()), contexto.AgentId, _instancia);
        int tamanho = Encoding.UTF8.GetByteCount(envelope.ToJsonString());
        if (tamanho > P.MaximoDe(tipo))
        {
            _registro.Erro("conexao.grande_demais", "mensagem maior que o limite do contrato (não enviada)", new { tipo, tamanho });
            return false;
        }

        await contexto.Conexao.EnviarAsync(envelope, contexto.Fim);
        return true;
    }

    /// <summary>Quanto esperar depois de cada fechamento, como <c>close-codes.json</c> pede.</summary>
    private TimeSpan Desfecho(int? codigo, string? motivo, TimeSpan? reconectarDepois)
    {
        switch (codigo)
        {
            case CodigosDeFechamento.Substituida:
                TimeSpan espera = _config.EsperaDepoisDeSubstituida;
                MudarSeDiferente(
                    Situacao.Substituido,
                    $"Outra conexão com a identidade desta máquina entrou no lugar desta. Nova tentativa às {Hora(espera)}.",
                    1004,
                    new { codigo, motivo, espera_segundos = (int)Math.Round(espera.TotalSeconds), nova_tentativa_em = Tempo.Formatar(_relogio.GetUtcNow() + espera) });
                return espera;
            case CodigosDeFechamento.RevogadoOuQuarentena:
            case CodigosDeFechamento.SessaoVencida:
            case CodigosDeFechamento.Identidade:
                _registro.Aviso("conexao.fechada", "o Portal fechou a conexão; abrindo outra sessão", new { codigo, motivo });
                return _esperaDaSessao.Proxima();
            case CodigosDeFechamento.ProtocoloIncompativel:
                MudarSeDiferente(Situacao.ProtocoloIncompativel, "O Portal não fala o protocolo desta versão do Agent.", 1005);
                return TimeSpan.FromHours(1);
        }

        TimeSpan volta = reconectarDepois ?? _esperaDeRede.Proxima();
        Falha(Situacao.SemConexao, "conexao.caiu", "A conexão com o Portal caiu", $"{codigo} {motivo}", espera: volta);
        return volta;
    }

    /// <summary>
    /// Fase 4: enquanto conectado, leva a máquina ao estado desejado (a versão do Portal Biason). Na conexão conta o
    /// andamento de novo; depois acorda com um estado desejado novo, ou a cada 30 min (5 min depois de uma falha, 10 s
    /// enquanto esta versão está em observação).
    /// Versão nova pronta: encerra o núcleo com <see cref="CodigosDeSaida.TrocarDeVersao"/>.
    /// </summary>
    private async Task AtualizarAsync(ContextoDaConexao contexto, PortalHttps portal)
    {
        bool contarDeNovo = true;
        while (!contexto.Fim.IsCancellationRequested)
        {
            DesfechoDaAtualizacao desfecho = await _atualizador.ConvergirAsync(
                portal,
                () => contexto.Token,
                andamento =>
                {
                    contexto.Fila.Enfileirar("agent.desired_state.status", andamento);
                    contexto.Avisar();
                },
                contarDeNovo,
                contexto.Fim,
                relatorio =>
                {
                    contexto.Fila.Enfileirar("agent.implantacao.relatorio", relatorio);
                    contexto.Avisar();
                });
            contarDeNovo = false;
            if (desfecho == DesfechoDaAtualizacao.TrocarDeVersao)
            {
                // Dá um instante para o andamento sair; o que não sair fica na fila e o núcleo novo reenvia.
                await EsperarAsync(TimeSpan.FromSeconds(2), contexto.Fim);
                _codigoDeSaida = CodigosDeSaida.TrocarDeVersao;
                _encerrar?.Cancel();
                return;
            }

            TimeSpan espera = desfecho switch
            {
                DesfechoDaAtualizacao.EmObservacao => TimeSpan.FromSeconds(10),
                DesfechoDaAtualizacao.TentarDepois => TimeSpan.FromMinutes(5),
                _ => TimeSpan.FromMinutes(30),
            };
            await _atualizador.EsperarAsync(espera, contexto.Fim);
        }
    }

    /// <summary>
    /// Fase 3: o inventário (<c>agent.profile.updated</c>) pela fila em disco, na conexão, a cada 6 horas e quando pedem
    /// (revisão nova do estado desejado, versão preparada, <c>agent.capabilities.request</c>). Pedidos que chegam juntos
    /// viram um só. Falhar em montar não derruba a conexão: tenta de novo no próximo pedido.
    /// Fase 4: só para o Portal que manda o recurso <c>inventario</c> (o antigo recusa a mensagem); o recurso chegando
    /// pede o inventário (<see cref="Atualizador.RevisaoNova"/>).
    /// </summary>
    private async Task MandarInventarioAsync(ContextoDaConexao contexto)
    {
        while (_pedidoDeInventario.Wait(0))
        {
            // O que foi pedido sem conexão já vai agora.
        }

        while (!contexto.Fim.IsCancellationRequested)
        {
            try
            {
                if (_recursos.ComInventario)
                {
                    JsonObject perfil = await Task.Run(_inventario.Coletar, contexto.Fim);
                    contexto.Fila.Enfileirar("agent.profile.updated", perfil);
                    contexto.Avisar();
                }
            }
            catch (Exception ex) when (ex is not OperationCanceledException)
            {
                _registro.Aviso("inventario.falhou", "não deu para montar o inventário agora", new { tipo = ex.GetType().Name, erro = ex.Message });
            }

            if (await _pedidoDeInventario.WaitAsync(IntervaloDoInventario, contexto.Fim))
            {
                await EsperarAsync(JuntarPedidosDeInventario, contexto.Fim);
                while (_pedidoDeInventario.Wait(0))
                {
                }
            }
        }
    }

    private void PedirInventario() => _pedidoDeInventario.Release();

    private JsonObject Capacidades(IdentidadeLocal identidade) =>
        Presenca.Capacidades(AgoraNoPortal(), Versao, identidade.Chave.NoTpm, _gerente?.PodeExecutar == true);

    /// <summary>A versão nova em observação só é confirmada pelo vigia depois de conectar ao Portal.</summary>
    private void MarcarConectou(DateTimeOffset quando)
    {
        try
        {
            VersoesNoDisco.MarcarConectou(_config.PastaDeDados, Versao, quando);
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            _registro.Aviso("versao.marca_conectou", "não deu para marcar a conexão para o vigia", new { erro = ex.Message });
        }
    }

    /// <summary>Marca o arquivo <c>estado\vivo</c>: o vigia reinicia o núcleo que parar de marcar (travado).</summary>
    private async Task ManterVivoAsync(CancellationToken parar)
    {
        string caminho = Path.Combine(_config.PastaDoEstado, "vivo");
        using var relogio = new PeriodicTimer(IntervaloDoVivo, _relogio);
        do
        {
            try
            {
                ArquivoAtomico.GravarTexto(caminho, $"{Environment.ProcessId} {Tempo.Formatar(_relogio.GetUtcNow())}");
                _status.Renovar();
            }
            catch (IOException)
            {
            }
            catch (UnauthorizedAccessException)
            {
            }
        }
        while (await relogio.WaitForNextTickAsync(parar));
    }

    private void MudarSeDiferente(Situacao situacao, string mensagem, int? idNoWindows = null, object? dados = null)
    {
        if (_status.Atual == situacao)
        {
            return;
        }

        _status.Mudar(situacao, mensagem);
        if (idNoWindows is { } id)
        {
            _registro.Importante(Nivel.Aviso, id, $"situacao.{StatusPublico.NomeDa(situacao)}", mensagem, dados ?? new { situacao = StatusPublico.NomeDa(situacao) });
        }
        else
        {
            _registro.Info($"situacao.{StatusPublico.NomeDa(situacao)}", mensagem);
        }
    }

    private void Falha(Situacao situacao, string evento, string mensagem, string? detalhe, int? idNoWindows = null, TimeSpan? espera = null)
    {
        bool mudou = _status.Atual != situacao;
        DateTimeOffset agora = _relogio.GetUtcNow();
        // A janela mostra a hora local da próxima tentativa; o registro guarda a mensagem fixa (para agrupar
        // repetições) e o instante em UTC nos dados.
        string paraAJanela = espera is { } p ? $"{mensagem}; nova tentativa às {Hora(p)}" : mensagem;
        _status.Mudar(situacao, paraAJanela, d => d.UltimaFalha = Tempo.Formatar(agora));
        var dados = new
        {
            detalhe,
            espera_segundos = espera is { } e ? (int?)Math.Round(e.TotalSeconds) : null,
            nova_tentativa_em = espera is { } f ? Tempo.Formatar(agora + f) : null,
        };
        if (mudou && idNoWindows is { } id)
        {
            _registro.Importante(Nivel.Erro, id, evento, mensagem, dados);
        }
        else
        {
            _registro.Aviso(evento, mensagem, dados);
        }
    }

    private async Task EsperarAsync(TimeSpan espera, CancellationToken parar)
    {
        if (espera <= TimeSpan.Zero)
        {
            return;
        }

        try
        {
            await Task.Delay(espera, _relogio, parar);
        }
        catch (OperationCanceledException)
        {
        }
    }

    private static async Task Silenciar(params Task[] tarefas)
    {
        foreach (Task tarefa in tarefas)
        {
            try
            {
                await tarefa;
            }
            catch (Exception)
            {
                // Já está encerrando: o que importa é o fechamento, registrado por quem chamou.
            }
        }
    }

    /// <summary>A hora local da próxima tentativa (o status.json é lido por quem está na máquina; "em 257 s" ficava parado).</summary>
    private string Hora(TimeSpan espera) =>
        TimeZoneInfo.ConvertTime(_relogio.GetUtcNow() + espera, TimeZoneInfo.Local).ToString("HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture);

    private static string LerVersao()
    {
        string? informada = typeof(Nucleo).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion;
        return (informada ?? "0.0.0").Split('+')[0];
    }

    /// <summary>O que as tarefas de uma conexão dividem.</summary>
    private sealed class ContextoDaConexao
    {
        private readonly SemaphoreSlim _aviso = new(0);

        public ContextoDaConexao(ConexaoComPortal conexao, string agentId, FilaLocal fila, CancellationToken fim)
        {
            Conexao = conexao;
            AgentId = agentId;
            Fila = fila;
            Fim = fim;
        }

        public ConexaoComPortal Conexao { get; }

        public string AgentId { get; }

        public FilaLocal Fila { get; }

        public CancellationToken Fim { get; }

        public string IdDoConnect { get; } = P.NovoMessageId();

        /// <summary>A sessão vigente (a renovação troca): as rotas HTTPS do Agent (downloads) usam.</summary>
        public string? Token { get; set; }

        public TaskCompletionSource<JsonObject> Handshake { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public string? ErroDoHandshake { get; set; }

        public string? MotivoDoDesligamento { get; set; }

        public TimeSpan? ReconectarDepois { get; set; }

        public void Avisar()
        {
            _aviso.Release();
        }

        public async Task EsperarAvisoAsync(TimeSpan ate)
        {
            await _aviso.WaitAsync(ate, Fim);
        }
    }
}
