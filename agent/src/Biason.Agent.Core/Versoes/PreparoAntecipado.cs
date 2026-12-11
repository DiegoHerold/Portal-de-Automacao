using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Dados;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Core.Portal;
using Biason.Agent.Core.Requisitos;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Versoes;

/// <summary>As peças da implantação (Fase 4): a configuração gravada, o registro das versões e os testes de prontidão.</summary>
public sealed record PecasDaImplantacao(ConfiguracoesDasAutomacoes Configuracoes, VersoesDisponiveis Versoes, TestesDeProntidao Testes);

/// <summary>
/// Prepara as versões atribuídas (ADR-045). Somente o commit de uma tentativa pode lançar a automação.
/// <para>
/// Fase 3 (ADR-058): a versão que traz <c>requisitos</c> no estado desejado é conferida antes de preparar
/// (<see cref="ConferenciaDosRequisitos"/>); faltando algo obrigatório, o item fica <c>nao_atende</c>, com os motivos, e
/// não é preparado (a próxima volta confere de novo: alguém pode ter instalado o que faltava). Sem <c>requisitos</c>, prepara
/// como antes. Cada item conta o andamento ao Portal a cada mudança: <c>verificando</c>, <c>baixando</c> (com o progresso,
/// no máximo uma vez a cada 10 s por item), <c>preparando</c>, <c>ok</c>, <c>falhou</c> (com o código) e <c>nao_atende</c>.
/// Download cortado: <c>falhou</c> com <c>PACKAGE_UNAVAILABLE</c>, e a próxima volta continua de onde parou.
/// </para>
/// <para>
/// Fase 4: a implantação em dez etapas (<see cref="Etapas"/>): diagnóstico, download, integridade, ambiente, pré-instalação
/// (o runtime Python), dependências (o venv), configuração (<see cref="ConfiguracoesDasAutomacoes"/>), testes de prontidão
/// (<see cref="TestesDeProntidao"/>), registro (<see cref="VersoesDisponiveis"/>) e disponível. Cada volta recomeça as
/// etapas; a concluída e ainda válida volta como <c>reaproveitada</c>. Com o recurso <c>implantacao</c> do Portal, o
/// andamento leva a <c>etapa</c>, os estados <c>testando</c> e <c>aguardando_configuracao</c>, e cada mudança sai também
/// no <c>agent.implantacao.relatorio</c>. Sem ele, o andamento é o do contrato básico (as regras são as mesmas).
/// </para>
/// </summary>
public sealed class PreparoAntecipado
{
    /// <summary>Entre dois andamentos só de progresso do mesmo item (a mudança de estado sai sempre).</summary>
    public static readonly TimeSpan IntervaloDoProgresso = TimeSpan.FromSeconds(10);

    /// <summary>Entre dois relatórios da mesma versão (o fim, a espera e o começo de um passo longo saem sempre).</summary>
    public static readonly TimeSpan IntervaloDoRelatorio = TimeSpan.FromSeconds(2);

    /// <summary>Reprovada com a mesma configuração: os testes só rodam de novo depois disto (a máquina não fica só testando).</summary>
    public static readonly TimeSpan EsperaDepoisDeReprovar = TimeSpan.FromMinutes(30);

    public const string TestesReprovados = "READINESS_FAILED";
    public const string ImplantacaoPendente = "IMPLANTACAO_PENDENTE";

    private readonly PacotesDeAutomacao _pacotes;
    private readonly AmbientesPython _python;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly ConferenciaDosRequisitos? _conferencia;
    private readonly PecasDaImplantacao _pecas;
    private readonly Lock _trava = new();
    private readonly Dictionary<(string Tipo, string Chave, string Versao), JsonObject> _itens = new();
    private readonly Dictionary<(string Tipo, string Chave, string Versao), DateTimeOffset> _progressoContadoEm = new();
    private readonly Dictionary<(string Chave, string Versao), RelatorioDaImplantacao> _relatorios = new();
    private long _revisao;
    private volatile bool _comImplantacao;
    private volatile bool _testando;

    /// <param name="conferencia">Sem ela (testes antigos), os requisitos não são conferidos.</param>
    /// <param name="implantacao">Sem elas, as da pasta de dados (e os testes de prontidão sem host de sessão: esperam).</param>
    public PreparoAntecipado(PacotesDeAutomacao pacotes, AmbientesPython python, Registro registro, TimeProvider relogio,
                             ConferenciaDosRequisitos? conferencia = null, PecasDaImplantacao? implantacao = null)
    {
        _pacotes = pacotes;
        _python = python;
        _registro = registro;
        _relogio = relogio;
        _conferencia = conferencia;
        _pecas = implantacao ?? new PecasDaImplantacao(
            new ConfiguracoesDasAutomacoes(pacotes.PastaDeDados, registro),
            new VersoesDisponiveis(Path.Combine(pacotes.PastaDeDados, "estado"), registro),
            new TestesDeProntidao(null, pacotes.PastaDeDados, registro, relogio));
    }

    /// <summary>Uma versão acabou de ficar pronta (o núcleo manda o inventário de novo).</summary>
    public Action? Preparou { get; set; }

    /// <summary>Há execução em andamento: os testes de prontidão esperam (o núcleo liga ao gerente das execuções).</summary>
    public Func<bool> MaquinaOcupada { get; set; } = () => false;

    /// <summary>O Agent está trocando de versão: os testes de prontidão esperam.</summary>
    public Func<bool> Atualizando { get; set; } = () => false;

    /// <summary>Os testes de prontidão de uma versão estão rodando: ofertas novas são recusadas (<c>AGENT_OVERLOADED</c>).</summary>
    public bool Testando => _testando;

    public PecasDaImplantacao Pecas => _pecas;

    /// <summary>
    /// Agent 0.5.0 (<c>contracts/dados/v1</c>): a conferência dos dados da automação na etapa <c>configuracao</c>, antes dos
    /// testes. Sem ela (testes antigos), o item <c>dados</c> do estado desejado não é conferido.
    /// </summary>
    public DadosDasAutomacoes? Dados { get; set; }

    /// <summary>
    /// A marca que decide se os testes valem: a da configuração, a do ambiente (Agent 0.5.0) e a dos dados (conjunto,
    /// identidade, estrutura, papel e tipo): mudou qualquer uma, a versão passa de novo pela configuração e pelos testes.
    /// </summary>
    public static string MarcaDoItem(string marcaDaConfiguracao, JsonNode? item) =>
        DadosDasAutomacoes.Marca(AmbienteDaAutomacao.Marca(marcaDaConfiguracao, item), item);

    public IEnumerable<JsonObject> Itens(long revisao)
    {
        lock (_trava)
        {
            if (_revisao != revisao)
            {
                return [];
            }

            return _comImplantacao ? _itens.Values.ToList() : _itens.Values.Select(ParaOContratoBasico).ToList();
        }
    }

    /// <param name="comImplantacao">O Portal manda o recurso <c>implantacao</c>: etapas, estados novos e o relatório.</param>
    /// <param name="relatar">Põe o <c>agent.implantacao.relatorio</c> na fila (só com <paramref name="comImplantacao"/>).</param>
    public async Task<bool> ConvergirAsync(long revisao, JsonArray? automacoes, JsonArray? runtimes, PortalHttps portal, Func<string?> token,
        Func<bool> vigente, Action informar, CancellationToken cancelamento, bool comImplantacao = false, Action<JsonObject>? relatar = null)
    {
        lock (_trava)
        {
            // O recurso chegou (ou saiu) na mesma revisão: tudo de novo, para o Portal receber as etapas e os relatórios
            // também das versões que já estavam prontas (o que vale é reaproveitado).
            if (_revisao != revisao || _comImplantacao != comImplantacao)
            {
                _itens.Clear();
                _progressoContadoEm.Clear();
                _relatorios.Clear();
                _revisao = revisao;
            }

            _comImplantacao = comImplantacao;
        }

        var volta = new Volta(revisao, runtimes, portal, token, vigente, informar, comImplantacao ? relatar : null, comImplantacao);
        bool tudoPronto = true;
        foreach (JsonNode? item in automacoes ?? new JsonArray())
        {
            cancelamento.ThrowIfCancellationRequested();
            if (!vigente() || token() is not { } sessao)
            {
                return false;
            }

            if (item is not JsonObject automacao || P.Texto(item, "kind") != "A" || P.Texto(item, "key") is not { } chave
                || P.Texto(item, "version") is not { } versao)
            {
                continue;
            }

            var id = ("automation", chave, versao);
            if (Estado(id) == "ok")
            {
                continue;
            }

            bool? pronta = await ImplantarAsync(volta, automacao, id, sessao, cancelamento);
            if (pronta is null)
            {
                return false;
            }

            tudoPronto &= pronta.Value;
        }

        return tudoPronto;
    }

    /// <summary>
    /// A oferta de uma versão que a implantação ainda não deixou disponível (ou que foi testada com outra configuração) é
    /// recusada: <c>IMPLANTACAO_PENDENTE</c> com o recurso (também a versão que o estado desejado ainda não trouxe); sem
    /// ele, <c>PACKAGE_PREPARATION_FAILED</c> e só para o que a implantação já decidiu (reprovada, sem configuração ou
    /// testada com outra). Pasta local: como antes (a tentativa prepara o pacote dela).
    /// </summary>
    public (string Codigo, string Motivo)? ConferirExecucao(JsonObject oferta, JsonObject? desejado, bool comImplantacao)
    {
        ArgumentNullException.ThrowIfNull(oferta);
        if (GerenteDeExecucoes.EhLocal(oferta) || P.Texto(oferta["automation"], "key") is not { } chave
            || P.Texto(oferta["automation"], "version") is not { } versao)
        {
            return null;
        }

        JsonObject? item = (desejado?["automations"] as JsonArray)?.OfType<JsonObject>()
            .FirstOrDefault(a => P.Texto(a, "kind") == "A" && P.Texto(a, "key") == chave && P.Texto(a, "version") == versao);
        VersaoRegistrada? registrada = _pecas.Versoes.Ler(chave, versao);
        bool outraConfiguracao = registrada is { ComTestes: true } && item is not null
            && MarcaDoItem(ConfiguracoesDasAutomacoes.Marca(ConfiguracoesDasAutomacoes.Valores(item, registrada.Campos)), item)
               != registrada.Marca;
        if (comImplantacao)
        {
            // Agent 0.5.0 (ADR-063): com o recurso, nenhuma versão roda sem a implantação ter terminado nesta máquina, nem
            // a que o estado desejado ainda não trouxe (a oferta chegou antes dele): o job volta para a fila e espera.
            if (registrada?.Situacao != VersaoRegistrada.Disponivel)
            {
                return (ImplantacaoPendente, MotivoDaPendencia(registrada));
            }

            return outraConfiguracao ? (ImplantacaoPendente, "a configuração mudou e a versão precisa passar nos testes de prontidão de novo") : null;
        }

        if (registrada is not null && (registrada.Situacao != VersaoRegistrada.Disponivel || outraConfiguracao))
        {
            return ("PACKAGE_PREPARATION_FAILED", outraConfiguracao
                ? "a configuração mudou e a versão precisa passar nos testes de prontidão de novo"
                : MotivoDaPendencia(registrada));
        }

        return null;
    }

    /// <returns><c>true</c>: disponível; <c>false</c>: ainda não (a próxima volta tenta de novo); <c>null</c>: a revisão mudou.</returns>
    private async Task<bool?> ImplantarAsync(Volta volta, JsonObject item, (string Tipo, string Chave, string Versao) id, string sessao,
        CancellationToken cancelamento)
    {
        (string chave, string versao) = (id.Chave, id.Versao);
        RelatorioDaImplantacao relatorio = Relatorio(chave, versao, volta.Revisao);
        relatorio.Recomecar();

        // ---------------------------------------------------------------- diagnostico
        if (item["requisitos"] is JsonObject requisitos && _conferencia is not null)
        {
            relatorio.Iniciar(Etapas.Diagnostico);
            if (volta.ComImplantacao && Estado(id) != "nao_atende")
            {
                Mudar(volta, id, "verificando", Etapas.Diagnostico);
            }

            Relatar(volta, relatorio);
            IReadOnlyList<MotivoDeNaoAtender> motivos = await _conferencia.ConferirAsync(requisitos, cancelamento);
            if (!volta.Vigente())
            {
                return null;
            }

            if (motivos.Count > 0)
            {
                relatorio.Falhar(Etapas.Diagnostico, null, "falta: " + string.Join("; ", motivos.Select(m => m.Requisito)));
                relatorio.Terminar(RelatorioDaImplantacao.NaoAtende);
                if (Marcar(id, "nao_atende", motivos: motivos, etapa: Etapas.Diagnostico))
                {
                    _registro.Aviso("preparo.nao_atende", "a máquina não atende aos requisitos da versão; não foi preparada",
                        new { chave, versao, requisitos = motivos.Select(m => m.Requisito).ToList() });
                    volta.Informar();
                }

                Relatar(volta, relatorio, forcar: true);
                return false;
            }

            relatorio.Concluir(Etapas.Diagnostico, "a máquina atende aos requisitos da versão");
        }
        else
        {
            relatorio.Pular(Etapas.Diagnostico, "a versão não declara requisitos");
        }

        var andamento = new Andamento();
        (string, string, string)? runtimeAberto = null;
        try
        {
            // ------------------------------------------------------------ download, integridade e ambiente
            relatorio.Iniciar(Etapas.Download);
            PacoteInstalado pacote = await _pacotes.PrepararAntecipadoAsync(volta.Portal, sessao, chave, versao, null,
                (passo, bytes, total) => NoPassoDoPacote(volta, id, relatorio, andamento, passo, bytes, total), cancelamento);
            if (andamento.Extraiu)
            {
                relatorio.Concluir(Etapas.Ambiente, "extraído numa pasta temporária, conferido arquivo a arquivo e movido para a pasta da versão");
            }
            else
            {
                if (relatorio.SituacaoDa(Etapas.Download) == "em_andamento")
                {
                    relatorio.Reaproveitar(Etapas.Download, "o pacote já estava na máquina");
                }

                relatorio.Concluir(Etapas.Integridade, "cada arquivo da pasta da versão confere com o manifesto assinado");
                relatorio.Reaproveitar(Etapas.Ambiente, "a pasta da versão já estava pronta");
            }

            EntradaDaAutomacao entrada = EntradaDaAutomacao.Do(pacote.Manifesto.Manifesto);
            if (!volta.Vigente())
            {
                return null;
            }

            Mudar(volta, id, "preparando", entrada.UsaOCanal ? Etapas.PreInstalacao : Etapas.Configuracao);

            // ------------------------------------------------------------ pre_instalacao e dependencias (Python)
            string? executavelPython = null;
            if (entrada.UsaOCanal)
            {
                andamento.Etapa = Etapas.PreInstalacao;
                relatorio.Iniciar(Etapas.PreInstalacao);
                Relatar(volta, relatorio);
                string versaoPython = AmbientesPython.VersaoPedida(pacote.Pasta);
                var doRuntime = ("runtime", AmbientesPython.ChaveDoRuntime, versaoPython);
                bool pedido = volta.Runtimes?.Any(r => P.Texto(r, "key") == AmbientesPython.ChaveDoRuntime && P.Texto(r, "version") == versaoPython) == true;
                AndamentoDoPreparo? andamentoDoRuntime = null;
                if (pedido && Estado(doRuntime) != "ok")
                {
                    runtimeAberto = doRuntime;
                    andamentoDoRuntime = (passo, progresso) => Andar(doRuntime, passo, progresso, volta.Informar, null);
                }

                bool runtimeBaixou = false;
                PacoteInstalado runtime = await _python.RuntimeAsync(volta.Portal, volta.Token() ?? sessao, pacote, andamentoDoRuntime, (passo, _, _) =>
                {
                    if (passo is PassoDoPacote.Baixando or PassoDoPacote.Extraindo && !runtimeBaixou)
                    {
                        runtimeBaixou = true;
                        Relatar(volta, relatorio, forcar: true);
                    }
                }, cancelamento);
                if (runtimeBaixou)
                {
                    relatorio.Concluir(Etapas.PreInstalacao, $"Python {versaoPython} baixado e conferido");
                }
                else
                {
                    relatorio.Reaproveitar(Etapas.PreInstalacao, $"Python {versaoPython} já estava na máquina");
                }

                if (pedido && Marcar(doRuntime, "ok"))
                {
                    volta.Informar();
                }

                runtimeAberto = null;
                andamento.Etapa = Etapas.Dependencias;
                relatorio.Iniciar(Etapas.Dependencias);
                Mudar(volta, id, "preparando", Etapas.Dependencias);
                Relatar(volta, relatorio, forcar: !_python.Pronto(pacote)); // montar o venv leva minutos
                (executavelPython, bool jaEstava) = await _python.AmbienteAsync(pacote, runtime, entrada.Modulo ?? "", cancelamento);
                if (jaEstava)
                {
                    relatorio.Reaproveitar(Etapas.Dependencias, "o venv da versão já estava montado e marcado como pronto");
                }
                else
                {
                    relatorio.Concluir(Etapas.Dependencias, "venv montado com as wheels do pacote (sem internet, conferidas por hash) e o módulo da entrada encontrado");
                }

                if (!volta.Vigente())
                {
                    return null;
                }
            }
            else
            {
                relatorio.Pular(Etapas.PreInstalacao, "a versão não usa Python");
                relatorio.Pular(Etapas.Dependencias, "a versão não usa Python");
            }

            // ------------------------------------------------------------ configuracao
            andamento.Etapa = Etapas.Configuracao;
            relatorio.Iniciar(Etapas.Configuracao);
            Mudar(volta, id, "preparando", Etapas.Configuracao);
            DescricaoDaVersao? descricao = DescricaoDaVersao.Ler(pacote.Pasta);
            JsonObject valores = ConfiguracoesDasAutomacoes.Valores(item, descricao?.Chaves);
            (string arquivo, string marcaDaConfiguracao, bool mudou) = _pecas.Configuracoes.Gravar(chave, valores);
            // Agent 0.5.0: a marca leva também a do ambiente (valor trocado no Portal: os testes rodam de novo) e a dos dados.
            string marca = MarcaDoItem(marcaDaConfiguracao, item);
            VersaoRegistrada? registrada = _pecas.Versoes.Ler(chave, versao);
            IReadOnlyList<CampoDaConfiguracao> faltando = descricao?.Faltando(valores) ?? [];
            IReadOnlyList<string> segredosFaltando = AmbienteDaAutomacao.SegredosFaltando(item);
            if (faltando.Count > 0 || segredosFaltando.Count > 0)
            {
                relatorio.ConfiguracaoFaltando = faltando.Select(c => c.Chave).ToList();
                relatorio.Aguardar(Etapas.Configuracao, string.Join("; ", new[]
                {
                    faltando.Count > 0 ? "sem valor: " + string.Join(", ", faltando.Select(c => c.Rotulo)) : null,
                    segredosFaltando.Count > 0 ? "sem valor no Portal (Requisitos da automação): " + string.Join(", ", segredosFaltando) : null,
                }.OfType<string>()));
                relatorio.Terminar(RelatorioDaImplantacao.AguardandoConfiguracao);
                if (registrada?.Situacao != VersaoRegistrada.AguardandoConfiguracao || registrada.Marca != marca)
                {
                    _pecas.Versoes.Gravar(new VersaoRegistrada(chave, versao, VersaoRegistrada.AguardandoConfiguracao, marca, descricao?.Chaves,
                        descricao?.TemProntidao == true && executavelPython is not null, volta.Revisao, _relogio.GetUtcNow(), null, null));
                }

                var motivos = faltando
                    .Select(c => new MotivoDeNaoAtender($"configuracao:{c.Chave}", RelatorioDaImplantacao.Cortar($"{c.Rotulo} sem valor", 300)))
                    .Concat(segredosFaltando.Select(s => new MotivoDeNaoAtender(RelatorioDaImplantacao.Cortar($"ambiente:{s}", 120),
                        RelatorioDaImplantacao.Cortar($"segredo {s} sem valor no Portal: preencha em Requisitos da automação", 300))))
                    .ToList();
                if (Marcar(id, "aguardando_configuracao", motivos: motivos, etapa: Etapas.Configuracao))
                {
                    _registro.Aviso("implantacao.aguardando_configuracao", "falta valor obrigatório na configuração da automação; a versão espera",
                        new { chave, versao, campos = faltando.Select(c => c.Chave).ToList(), segredos = segredosFaltando }); // só as chaves
                    volta.Informar();
                }

                Relatar(volta, relatorio, forcar: true);
                return false;
            }

            // ------------------------------------------------------------ dados (Agent 0.5.0, contracts/dados/v1)
            if (item["dados"] is JsonObject && Dados is not null)
            {
                ConferenciaDosDados dados = await Dados.ConferirNaImplantacaoAsync(chave, versao, item, descricao, executavelPython, pacote.Pasta,
                    volta.Portal, volta.Token() ?? sessao, cancelamento);
                if (!volta.Vigente())
                {
                    return null;
                }

                if (dados.Situacao != "ok")
                {
                    return ParouNosDados(volta, id, relatorio, dados, registrada, marca, descricao, executavelPython is not null);
                }
            }

            if (mudou)
            {
                relatorio.Concluir(Etapas.Configuracao, descricao is null
                    ? "o pacote não descreve a configuração: os valores foram gravados como vieram"
                    : $"configuração gravada ({valores.Count} de {descricao.Campos.Count} campos com valor)");
            }
            else
            {
                relatorio.Reaproveitar(Etapas.Configuracao, "a configuração não mudou");
            }

            // ------------------------------------------------------------ testes
            andamento.Etapa = Etapas.Testes;
            bool comTestes = descricao?.TemProntidao == true && executavelPython is not null;
            if (!comTestes)
            {
                string motivo = descricao is null
                    ? "o pacote foi publicado antes da descrição da versão (.portal/automacao.json): sem testes de prontidão"
                    : executavelPython is null
                        ? "a versão não é Python: sem o SDK, sem testes de prontidão"
                        : "a versão não traz o SDK com os testes de prontidão (contrato anterior a 1.2, sem testes.prontidao)";
                relatorio.Testes = TestesDeProntidao.NaoAplicavel(motivo);
                relatorio.Pular(Etapas.Testes, motivo);
            }
            else if (registrada is { Situacao: VersaoRegistrada.Disponivel, ComTestes: true } && registrada.Marca == marca)
            {
                relatorio.Testes = registrada.Testes?.DeepClone() as JsonObject;
                relatorio.Reaproveitar(Etapas.Testes, "aprovados antes, com a mesma configuração");
            }
            else if (registrada is { ComTestes: true, Situacao: VersaoRegistrada.Reprovada or VersaoRegistrada.NaoTestada } && registrada.Marca == marca
                     && _relogio.GetUtcNow() - registrada.Em < EsperaDepoisDeReprovar)
            {
                // Reprovada há pouco com esta configuração: o resultado guardado vale até a espera passar.
                relatorio.Testes = registrada.Testes?.DeepClone() as JsonObject;
                relatorio.Falhar(Etapas.Testes, TestesReprovados,
                    $"{registrada.Detalhe ?? "reprovada"}; os testes rodam de novo a partir de {Tempo.Formatar(registrada.Em + EsperaDepoisDeReprovar)}");
                relatorio.Terminar(registrada.Situacao == VersaoRegistrada.Reprovada ? RelatorioDaImplantacao.Reprovada : RelatorioDaImplantacao.Falhou);
                if (Marcar(id, "falhou", TestesReprovados, etapa: Etapas.Testes))
                {
                    volta.Informar();
                }

                Relatar(volta, relatorio, forcar: true);
                return false;
            }
            else
            {
                RodadaDaProntidao rodada;
                _testando = true; // antes de olhar a máquina: nenhuma oferta entra entre a conferência e o lançamento
                try
                {
                    string? espera = MaquinaOcupada() ? "esperando a máquina ficar livre: há automação rodando"
                        : Atualizando() ? "esperando o Agent terminar a troca de versão"
                        : !_pecas.Testes.HostConectado ? "esperando alguém entrar no Windows com a conta que executa para rodar os testes"
                        : null;
                    if (espera is not null)
                    {
                        relatorio.Aguardar(Etapas.Testes, espera);
                        Mudar(volta, id, "preparando", Etapas.Testes);
                        Relatar(volta, relatorio, forcar: true);
                        return false;
                    }

                    ValoresDoAmbiente? variaveis = null;
                    if (AmbienteDaAutomacao.Pede(item))
                    {
                        try
                        {
                            variaveis = await AmbienteDaAutomacao.PedirAsync(volta.Portal, volta.Token() ?? sessao, chave, versao, "teste", null, cancelamento);
                        }
                        catch (FalhaDoAmbiente ex)
                        {
                            _registro.Aviso("implantacao.ambiente_indisponivel", "as variáveis de ambiente não vieram do Portal; os testes esperam",
                                new { chave, versao, codigo = ex.Codigo, detalhe = ex.Detalhe });
                            relatorio.Aguardar(Etapas.Testes, $"esperando o Portal entregar as variáveis de ambiente ({ex.Detalhe})");
                            Mudar(volta, id, "preparando", Etapas.Testes);
                            Relatar(volta, relatorio, forcar: true);
                            return false;
                        }

                        if (variaveis.Faltando.Count > 0)
                        {
                            // O estado desejado ainda não trouxe a falta (o valor sumiu depois): espera a configuração, sem testar.
                            relatorio.Aguardar(Etapas.Testes, "sem valor no Portal (Requisitos da automação): " + string.Join(", ", variaveis.Faltando));
                            Mudar(volta, id, "preparando", Etapas.Testes);
                            Relatar(volta, relatorio, forcar: true);
                            return false;
                        }

                        _registro.Info("implantacao.ambiente", "variáveis de ambiente recebidas para os testes",
                            new { chave, versao, variaveis = variaveis.Variaveis.Keys.Order(StringComparer.Ordinal).ToList() }); // só os nomes
                    }

                    relatorio.Iniciar(Etapas.Testes);
                    Mudar(volta, id, "testando", Etapas.Testes);
                    Relatar(volta, relatorio, forcar: true);
                    rodada = await _pecas.Testes.RodarAsync(chave, versao, executavelPython!, pacote.Pasta, arquivo, descricao!, cancelamento,
                        _pacotes.PastaDeDadosDa(chave), variaveis, DadosDasAutomacoes.AmbienteDosDados(item["dados"]));
                }
                finally
                {
                    _testando = false;
                }

                if (rodada.Resultado == ResultadoDaProntidao.SemHost)
                {
                    relatorio.Aguardar(Etapas.Testes, rodada.Detalhe);
                    Mudar(volta, id, "preparando", Etapas.Testes);
                    Relatar(volta, relatorio, forcar: true);
                    return false;
                }

                relatorio.Testes = rodada.Testes;
                if (rodada.Resultado != ResultadoDaProntidao.Aprovada)
                {
                    bool reprovada = rodada.Resultado == ResultadoDaProntidao.Reprovada;
                    relatorio.Falhar(Etapas.Testes, TestesReprovados, rodada.Detalhe);
                    relatorio.Terminar(reprovada ? RelatorioDaImplantacao.Reprovada : RelatorioDaImplantacao.Falhou);
                    _pecas.Versoes.Gravar(new VersaoRegistrada(chave, versao, reprovada ? VersaoRegistrada.Reprovada : VersaoRegistrada.NaoTestada,
                        marca, descricao!.Chaves, true, volta.Revisao, _relogio.GetUtcNow(), Guardar(rodada.Testes), rodada.Detalhe));
                    _registro.Aviso("implantacao.reprovada", $"a versão não passou nos testes de prontidão; não fica disponível: {rodada.Detalhe}",
                        new { chave, versao, resultado = rodada.Resultado.ToString(), detalhe = rodada.Detalhe, reprovados = Reprovados(rodada.Testes), rodada = relatorio.Rodada });
                    if (Marcar(id, "falhou", TestesReprovados, etapa: Etapas.Testes))
                    {
                        volta.Informar();
                    }

                    Relatar(volta, relatorio, forcar: true);
                    return false;
                }

                relatorio.Concluir(Etapas.Testes, rodada.Detalhe);
                if (!volta.Vigente())
                {
                    return null;
                }
            }

            // ------------------------------------------------------------ registro
            andamento.Etapa = Etapas.Registro;
            relatorio.Iniciar(Etapas.Registro);
            Mudar(volta, id, "preparando", Etapas.Registro);
            (string executavel, _) = entrada.Comando(pacote.Pasta, executavelPython);
            if (!File.Exists(executavel))
            {
                throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "o executável necessário não está disponível");
            }

            if (registrada is { Situacao: VersaoRegistrada.Disponivel } && registrada.Marca == marca && registrada.ComTestes == comTestes)
            {
                relatorio.Reaproveitar(Etapas.Registro, "já estava registrada como disponível, com a mesma configuração");
            }
            else
            {
                _pecas.Versoes.Gravar(new VersaoRegistrada(chave, versao, VersaoRegistrada.Disponivel, marca, descricao?.Chaves, comTestes,
                    volta.Revisao, _relogio.GetUtcNow(), Guardar(relatorio.Testes), null));
                relatorio.Concluir(Etapas.Registro, comTestes
                    ? "registrada como disponível, com a marca da configuração testada"
                    : "registrada como disponível (sem testes de prontidão)");
            }

            // ------------------------------------------------------------ disponivel
            relatorio.Iniciar(Etapas.Disponivel);
            relatorio.Concluir(Etapas.Disponivel, "a versão pode ser executada nesta máquina");
            relatorio.Terminar(RelatorioDaImplantacao.Disponivel);
            if (Marcar(id, "ok", etapa: Etapas.Disponivel))
            {
                volta.Informar();
                Preparou?.Invoke();
            }

            Relatar(volta, relatorio, forcar: true);
            return true;
        }
        catch (FalhaDoPacote ex)
        {
            string etapa = andamento.Etapa;
            if (etapa == Etapas.Download && !andamento.Baixou && !andamento.Recebido && ex.Codigo == "PACKAGE_PREPARATION_FAILED")
            {
                // A cadeia de assinatura (ou a chave e a versão) não conferiu: o manifesto chegou, a integridade não.
                relatorio.Concluir(Etapas.Download, "manifesto assinado e declaração de chaves recebidos");
                etapa = Etapas.Integridade;
            }

            string detalhe = Detalhe(ex);
            Falhou(volta, id, relatorio, etapa, runtimeAberto, ex.Codigo, detalhe);
            _registro.Aviso("preparo.recusado", $"a versão não ficou pronta na etapa {etapa}: {detalhe}",
                new { chave, versao, codigo = ex.Codigo, etapa, detalhe, rodada = relatorio.Rodada });
            return false;
        }
        catch (PortalInalcancavel ex)
        {
            // O que já chegou fica em recebidos\: a próxima volta continua de onde parou.
            Falhou(volta, id, relatorio, andamento.Etapa, runtimeAberto, "PACKAGE_UNAVAILABLE", "o download foi interrompido; continua de onde parou na próxima volta");
            _registro.Aviso("preparo.sem_portal", "o download foi interrompido; continua de onde parou na próxima volta",
                new { chave, versao, erro = ex.Message });
            return false;
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or HttpRequestException or TimeoutException
                                       or InvalidDataException)
        {
            string codigo = ex switch
            {
                UnauthorizedAccessException => "AGENT_FILE_ACCESS_DENIED",
                IOException => "AGENT_DISK_ERROR",
                HttpRequestException or TimeoutException => "PORTAL_COMMUNICATION_FAILED",
                _ => "PACKAGE_PREPARATION_FAILED",
            };
            string detalhe = $"{ex.GetType().Name} na etapa {andamento.Etapa}: {ex.Message}";
            Falhou(volta, id, relatorio, andamento.Etapa, runtimeAberto, codigo, detalhe);
            _registro.Aviso("preparo.falhou", $"a versão não ficou pronta na etapa {andamento.Etapa}: {ex.Message}",
                new { chave, versao, codigo, tipo = ex.GetType().Name, etapa = andamento.Etapa, detalhe = ex.Message, rodada = relatorio.Rodada });
            return false;
        }
    }

    /// <summary>
    /// Os dados da automação não deixaram seguir para os testes (Agent 0.5.0). Sem dados, com outra identidade ou outra
    /// estrutura: <c>aguardando_configuracao</c> com o motivo, e a versão fica registrada assim (a oferta é recusada). Bloqueio
    /// ou principal fora: o mesmo estado, mas o registro não muda (passa sozinho; a oferta é recusada pelos dados). Esperar
    /// (sem host de sessão, sem as variáveis): a etapa espera. Rotina que falhou: <c>falhou</c> com o código.
    /// </summary>
    private bool ParouNosDados(Volta volta, (string Tipo, string Chave, string Versao) id, RelatorioDaImplantacao relatorio, ConferenciaDosDados dados,
        VersaoRegistrada? registrada, string marca, DescricaoDaVersao? descricao, bool comPython)
    {
        (string chave, string versao) = (id.Chave, id.Versao);
        switch (dados.Situacao)
        {
            case "esperar":
                relatorio.Aguardar(Etapas.Configuracao, dados.Detalhe);
                Mudar(volta, id, "preparando", Etapas.Configuracao);
                Relatar(volta, relatorio, forcar: true);
                return false;

            case "aguardando":
                relatorio.Aguardar(Etapas.Configuracao, dados.Detalhe);
                relatorio.Terminar(RelatorioDaImplantacao.AguardandoConfiguracao);
                if (!dados.Passageiro && (registrada?.Situacao != VersaoRegistrada.AguardandoConfiguracao || registrada.Marca != marca))
                {
                    _pecas.Versoes.Gravar(new VersaoRegistrada(chave, versao, VersaoRegistrada.AguardandoConfiguracao, marca, descricao?.Chaves,
                        descricao?.TemProntidao == true && comPython, volta.Revisao, _relogio.GetUtcNow(), null, dados.Detalhe));
                }

                if (Marcar(id, "aguardando_configuracao", motivos: [new MotivoDeNaoAtender(dados.Motivo!, RelatorioDaImplantacao.Cortar(dados.Detalhe, 300))],
                        etapa: Etapas.Configuracao))
                {
                    _registro.Aviso("implantacao.dados_pendentes", $"os dados da automação não estão prontos nesta máquina; a versão espera: {dados.Detalhe}",
                        new { chave, versao, motivo = dados.Motivo, codigo = dados.Codigo });
                    volta.Informar();
                }

                Relatar(volta, relatorio, forcar: true);
                return false;

            default:
                relatorio.Falhar(Etapas.Configuracao, dados.Codigo, dados.Detalhe);
                relatorio.Terminar(RelatorioDaImplantacao.Falhou);
                if (Marcar(id, "falhou", dados.Codigo, etapa: Etapas.Configuracao))
                {
                    _registro.Aviso("implantacao.dados_falharam", $"a conferência dos dados falhou: {dados.Detalhe}",
                        new { chave, versao, codigo = dados.Codigo });
                    volta.Informar();
                }

                Relatar(volta, relatorio, forcar: true);
                return false;
        }
    }

    /// <summary>Cada passo do pacote vira etapa no relatório e estado no andamento (download, integridade, ambiente).</summary>
    private void NoPassoDoPacote(Volta volta, (string Tipo, string Chave, string Versao) id, RelatorioDaImplantacao relatorio, Andamento andamento,
        PassoDoPacote passo, long bytes, long total)
    {
        switch (passo)
        {
            case PassoDoPacote.ConferindoAPasta:
                andamento.PastaExistia = true;
                andamento.Etapa = Etapas.Integridade;
                relatorio.Reaproveitar(Etapas.Download, "o pacote já estava na máquina");
                relatorio.Iniciar(Etapas.Integridade);
                Mudar(volta, id, "verificando", Etapas.Integridade);
                Relatar(volta, relatorio);
                break;

            case PassoDoPacote.JaRecebido:
                // O pacote inteiro já estava em recebidos\ (de uma volta anterior): nada a baixar.
                Reabrir(relatorio, andamento);
                andamento.Recebido = true;
                andamento.Etapa = Etapas.Download;
                relatorio.Reaproveitar(Etapas.Download, "o pacote já tinha chegado inteiro numa volta anterior");
                Andar(id, PassoDoPreparo.Baixando, Percentual(bytes, total), volta.Informar, Etapas.Download);
                break;

            case PassoDoPacote.Baixando when !andamento.Baixou:
                Reabrir(relatorio, andamento);
                andamento.Baixou = true;
                andamento.Etapa = Etapas.Download;
                andamento.BytesNoInicio = bytes;
                andamento.MarcaDoInicio = _relogio.GetTimestamp();
                relatorio.Iniciar(Etapas.Download);
                relatorio.TentativasDoDownload++;
                relatorio.Baixando(bytes, total, null);
                Andar(id, PassoDoPreparo.Baixando, Percentual(bytes, total), volta.Informar, Etapas.Download);
                Relatar(volta, relatorio, forcar: true);
                break;

            case PassoDoPacote.Baixando:
                if (bytes < andamento.BytesNoInicio)
                {
                    // O Portal ignorou o Range e mandou do começo: a velocidade conta daqui.
                    andamento.BytesNoInicio = bytes;
                    andamento.MarcaDoInicio = _relogio.GetTimestamp();
                }

                double segundos = _relogio.GetElapsedTime(andamento.MarcaDoInicio).TotalSeconds;
                relatorio.Baixando(bytes, total, segundos >= 1 ? (long)((bytes - andamento.BytesNoInicio) / segundos) : null);
                Andar(id, PassoDoPreparo.Baixando, Percentual(bytes, total), volta.Informar, Etapas.Download);
                Relatar(volta, relatorio, intervalo: IntervaloDoProgresso);
                break;

            case PassoDoPacote.ConferindoOPacote:
                if (andamento.Baixou)
                {
                    relatorio.Concluir(Etapas.Download, $"{total} bytes recebidos e assinatura conferida");
                }

                andamento.Etapa = Etapas.Integridade;
                relatorio.Iniciar(Etapas.Integridade);
                Mudar(volta, id, "verificando", Etapas.Integridade);
                Relatar(volta, relatorio);
                break;

            case PassoDoPacote.Extraindo:
                relatorio.Concluir(Etapas.Integridade, "tamanho e SHA-256 do pacote conferem com o manifesto assinado");
                andamento.Extraiu = true;
                andamento.Etapa = Etapas.Ambiente;
                relatorio.Iniciar(Etapas.Ambiente);
                if (volta.ComImplantacao)
                {
                    Mudar(volta, id, "preparando", Etapas.Ambiente);
                }

                Relatar(volta, relatorio);
                break;
        }
    }

    /// <summary>A pasta da versão existia mas não conferiu: o pacote é baixado de novo (a integridade e o ambiente recomeçam).</summary>
    private static void Reabrir(RelatorioDaImplantacao relatorio, Andamento andamento)
    {
        if (andamento.PastaExistia && !andamento.Baixou && !andamento.Recebido)
        {
            relatorio.Reabrir(Etapas.Integridade);
            relatorio.Reabrir(Etapas.Ambiente);
        }
    }

    private static int Percentual(long bytes, long total) => total > 0 ? (int)Math.Clamp(bytes * 100 / total, 0, 100) : 0;

    /// <summary>Um passo do download ou da conferência. O progresso sozinho sai no máximo a cada <see cref="IntervaloDoProgresso"/>.</summary>
    private void Andar((string Tipo, string Chave, string Versao) id, PassoDoPreparo passo, int? progresso, Action informar, string? etapa)
    {
        string estado = passo == PassoDoPreparo.Baixando ? "baixando" : "verificando";
        DateTimeOffset agora = _relogio.GetUtcNow();
        lock (_trava)
        {
            if (estado == "baixando" && _itens.TryGetValue(id, out JsonObject? atual) && P.Texto(atual, "state") == "baixando"
                && _progressoContadoEm.TryGetValue(id, out DateTimeOffset contadoEm) && agora - contadoEm < IntervaloDoProgresso)
            {
                return;
            }
        }

        if (!Marcar(id, estado, progresso: estado == "baixando" ? progresso ?? 0 : null, etapa: etapa))
        {
            return;
        }

        if (estado == "baixando")
        {
            lock (_trava)
            {
                _progressoContadoEm[id] = agora;
            }
        }

        informar();
    }

    private void Falhou(Volta volta, (string Tipo, string Chave, string Versao) id, RelatorioDaImplantacao relatorio, string etapa,
        (string, string, string)? runtimeAberto, string codigo, string detalhe)
    {
        relatorio.Falhar(etapa, codigo, detalhe);
        relatorio.Terminar(RelatorioDaImplantacao.Falhou);
        bool mudou = Marcar(id, "falhou", codigo, etapa: etapa);
        if (runtimeAberto is { } runtime && Estado(runtime) != "ok")
        {
            mudou |= Marcar(runtime, "falhou", codigo);
        }

        if (mudou)
        {
            volta.Informar();
        }

        Relatar(volta, relatorio, forcar: true);
    }

    private void Mudar(Volta volta, (string Tipo, string Chave, string Versao) id, string estado, string etapa)
    {
        if (Marcar(id, estado, etapa: etapa))
        {
            volta.Informar();
        }
    }

    /// <summary>
    /// Põe o relatório na fila (só com o recurso). Fora o <paramref name="forcar"/> (fim, espera, começo de passo longo), no
    /// máximo um a cada <see cref="IntervaloDoRelatorio"/> (o progresso do download, <see cref="IntervaloDoProgresso"/>);
    /// igual ao último mandado (fora os horários), não sai.
    /// </summary>
    private void Relatar(Volta volta, RelatorioDaImplantacao relatorio, bool forcar = false, TimeSpan? intervalo = null)
    {
        if (volta.Relatar is null)
        {
            return;
        }

        DateTimeOffset agora = _relogio.GetUtcNow();
        if (!forcar && relatorio.EnviadoEm is { } em && agora - em < (intervalo ?? IntervaloDoRelatorio))
        {
            return;
        }

        JsonObject payload = relatorio.ParaOPortal(P.MaximoDe("agent.implantacao.relatorio") - 1_024);
        string semHorarios = SemHorarios(payload);
        if (semHorarios == relatorio.UltimoEnviado)
        {
            return;
        }

        relatorio.EnviadoEm = agora;
        relatorio.UltimoEnviado = semHorarios;
        volta.Relatar(payload);
    }

    private static string SemHorarios(JsonObject relatorio)
    {
        var copia = (JsonObject)relatorio.DeepClone();
        copia.Remove("atualizada_em");
        copia.Remove("rodada"); // a mesma falha numa volta nova não sai de novo
        foreach (JsonObject etapa in (copia["etapas"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            etapa.Remove("inicio");
            etapa.Remove("fim");
            etapa.Remove("duracao_ms");
            etapa.Remove("bytes_por_segundo");
        }

        return copia.ToJsonString();
    }

    private RelatorioDaImplantacao Relatorio(string chave, string versao, long revisao)
    {
        lock (_trava)
        {
            if (!_relatorios.TryGetValue((chave, versao), out RelatorioDaImplantacao? relatorio) || relatorio.Revisao != revisao)
            {
                _relatorios[(chave, versao)] = relatorio = new RelatorioDaImplantacao(chave, versao, revisao, _relogio);
            }

            return relatorio;
        }
    }

    /// <summary>O bloco <c>testes</c> que fica no registro (cabe em <see cref="VersoesDisponiveis.BytesDosTestes"/>).</summary>
    private static JsonObject? Guardar(JsonObject? testes)
    {
        if (testes is null)
        {
            return null;
        }

        var envelope = new JsonObject { ["testes"] = testes.DeepClone() };
        RelatorioDaImplantacao.Caber(envelope, VersoesDisponiveis.BytesDosTestes);
        return envelope["testes"]!.DeepClone().AsObject();
    }

    /// <summary>Os testes que não aprovaram (chave, situação e o erro): o log diz qual, não só que reprovou.</summary>
    private static List<object> Reprovados(JsonObject? testes) =>
        (testes?["itens"] as JsonArray ?? [])
            .OfType<JsonObject>()
            .Where(i => P.Texto(i, "situacao") != "aprovado")
            .Select(i => (object)new { chave = P.Texto(i, "chave"), situacao = P.Texto(i, "situacao"), erro = P.Texto(i, "erro") ?? P.Texto(i, "obtido") })
            .ToList();

    private static string MotivoDaPendencia(VersaoRegistrada? registrada) => registrada?.Situacao switch
    {
        null => "a implantação desta versão ainda não terminou nesta máquina",
        VersaoRegistrada.Reprovada => "a versão foi reprovada nos testes de prontidão desta máquina",
        VersaoRegistrada.NaoTestada => "os testes de prontidão desta versão não rodaram nesta máquina",
        VersaoRegistrada.AguardandoConfiguracao => "falta valor obrigatório na configuração desta automação nesta máquina",
        _ => "a versão não está disponível nesta máquina",
    };

    private static string Detalhe(FalhaDoPacote ex) =>
        ex.Message.StartsWith(ex.Codigo + ": ", StringComparison.Ordinal) ? ex.Message[(ex.Codigo.Length + 2)..] : ex.Message;

    /// <summary>
    /// O item como o contrato básico aceita (Portal sem o recurso <c>implantacao</c>): sem <c>etapa</c>; <c>testando</c>
    /// conta como <c>preparando</c>; <c>aguardando_configuracao</c>, como <c>falhou</c> com <c>PACKAGE_PREPARATION_FAILED</c>.
    /// </summary>
    private static JsonObject ParaOContratoBasico(JsonObject item)
    {
        if (item["etapa"] is null && P.Texto(item, "state") is not ("testando" or "aguardando_configuracao"))
        {
            return item;
        }

        var basico = (JsonObject)item.DeepClone();
        basico.Remove("etapa");
        switch (P.Texto(basico, "state"))
        {
            case "testando":
                basico["state"] = "preparando";
                break;
            case "aguardando_configuracao":
                basico["state"] = "falhou";
                basico.Remove("motivos");
                basico["error_code"] = "PACKAGE_PREPARATION_FAILED";
                break;
        }

        return basico;
    }

    private string? Estado((string Tipo, string Chave, string Versao) id)
    {
        lock (_trava)
        {
            return _itens.TryGetValue(id, out JsonObject? item) ? P.Texto(item, "state") : null;
        }
    }

    /// <summary>
    /// Grava o item. O <c>since</c> só muda quando o estado muda (o progresso, os motivos e a etapa não). <c>false</c> se
    /// nada mudou (não precisa contar de novo). Sem o recurso <c>implantacao</c>, já grava como o contrato básico aceita.
    /// </summary>
    private bool Marcar((string Tipo, string Chave, string Versao) id, string estado, string? codigo = null, int? progresso = null,
                        IReadOnlyList<MotivoDeNaoAtender>? motivos = null, string? etapa = null)
    {
        if (!_comImplantacao)
        {
            etapa = null;
            if (estado == "testando")
            {
                estado = "preparando";
            }
            else if (estado == "aguardando_configuracao")
            {
                (estado, codigo, motivos) = ("falhou", "PACKAGE_PREPARATION_FAILED", null);
            }
        }

        lock (_trava)
        {
            _itens.TryGetValue(id, out JsonObject? anterior);
            string desde = anterior is not null && P.Texto(anterior, "state") == estado && P.Texto(anterior, "since") is { } jaDesde
                ? jaDesde
                : Tempo.Formatar(_relogio.GetUtcNow());
            var item = new JsonObject
            {
                ["kind"] = id.Tipo,
                ["key"] = id.Chave,
                ["version"] = id.Versao,
                ["state"] = estado,
                ["since"] = desde,
            };
            if (progresso is { } quanto)
            {
                item["progresso"] = Math.Clamp(quanto, 0, 100);
            }

            if (motivos is { Count: > 0 })
            {
                item["motivos"] = new JsonArray(motivos
                    .Take(ConferenciaDosRequisitos.MaximoDeMotivos)
                    .Select(m => (JsonNode?)new JsonObject { ["requisito"] = m.Requisito, ["detalhe"] = m.Detalhe })
                    .ToArray());
            }

            if (codigo is not null)
            {
                item["error_code"] = codigo;
            }

            if (etapa is not null && id.Tipo == "automation")
            {
                item["etapa"] = etapa;
            }

            if (anterior is not null && JsonNode.DeepEquals(anterior, item))
            {
                return false;
            }

            _itens[id] = item;
            return true;
        }
    }

    /// <summary>O que vale para a volta inteira.</summary>
    private sealed record Volta(
        long Revisao,
        JsonArray? Runtimes,
        PortalHttps Portal,
        Func<string?> Token,
        Func<bool> Vigente,
        Action Informar,
        Action<JsonObject>? Relatar,
        bool ComImplantacao);

    /// <summary>Onde a implantação de uma versão está (para pôr a falha na etapa certa) e o que o pacote fez.</summary>
    private sealed class Andamento
    {
        public string Etapa { get; set; } = Etapas.Download;

        public bool PastaExistia { get; set; }

        public bool Recebido { get; set; }

        public bool Baixou { get; set; }

        public bool Extraiu { get; set; }

        public long BytesNoInicio { get; set; }

        public long MarcaDoInicio { get; set; }
    }
}
