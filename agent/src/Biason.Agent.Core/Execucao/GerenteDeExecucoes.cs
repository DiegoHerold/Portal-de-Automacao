using System.Collections.Concurrent;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// As execuções desta máquina (plano, seção 7.4; Fase 5). Decide a oferta (validação final de admissão: o Portal escolhe,
/// o Agent pode recusar), guarda a vaga até o <c>execution.commit</c> e só então começa a tentativa. Recusar não é falha da
/// automação: o job volta para a fila.
/// </summary>
/// <remarks>
/// Vagas (ADR-019): automação de tela ocupa a máquina sozinha; navegador e segundo plano rodam juntos até
/// <see cref="LimiteSimultaneas"/>. Sem host de sessão conectado, nada é aceito.
/// </remarks>
public sealed class GerenteDeExecucoes
{
    public const int LimiteSimultaneas = 2;

    /// <summary>Vaga aceita e sem commit some depois disto (o Portal já desistiu dela).</summary>
    public static readonly TimeSpan EsperaDoCommit = TimeSpan.FromMinutes(2);

    private readonly ILancador _lancador;
    private readonly PacotesDeAutomacao _pacotes;
    private readonly AmbientesPython _python;
    private readonly Configuracao _config;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly Func<bool> _atualizando;
    private readonly IJanelaLocal? _janela;
    private readonly ConcurrentDictionary<string, Vaga> _vagas = new(StringComparer.Ordinal);
    private ISaidaParaOPortal? _saida;

    public GerenteDeExecucoes(
        ILancador lancador,
        PacotesDeAutomacao pacotes,
        Configuracao config,
        Registro registro,
        TimeProvider relogio,
        Func<bool> atualizando,
        IJanelaLocal? janela = null,
        AmbientesPython? python = null)
    {
        _lancador = lancador;
        _janela = janela;
        _pacotes = pacotes;
        _python = python ?? new AmbientesPython(pacotes, registro);
        _config = config;
        _registro = registro;
        _relogio = relogio;
        _atualizando = atualizando;
        ApagarSobras();
    }

    /// <summary>
    /// Fase 4: a versão da oferta está disponível nesta máquina? <c>null</c>: sim (ou não se sabe: como antes); senão, o
    /// código e o motivo da recusa (<c>IMPLANTACAO_PENDENTE</c>). Pasta local não passa por aqui.
    /// </summary>
    public Func<JsonObject, (string Codigo, string Motivo)?>? ConferirVersao { get; set; }

    /// <summary>Fase 4: os testes de prontidão de uma versão estão rodando (ocupam a máquina como uma execução).</summary>
    public Func<bool> Testando { get; set; } = () => false;

    /// <summary>Agent 0.5.0: a versão da oferta tem variáveis de ambiente no estado desejado (a tentativa pede os valores ao Portal).</summary>
    public Func<JsonObject, bool> PedeAmbiente { get; set; } = _ => false;

    /// <summary>
    /// Agent 0.5.0 (<c>contracts/dados/v1</c>): os dados da automação da oferta estão bloqueados nesta máquina
    /// (<c>DADOS_BLOQUEADOS</c>) ou não estão prontos (<c>DADOS_INDISPONIVEIS</c>)? <c>null</c>: podem ser usados.
    /// </summary>
    public Func<JsonObject, (string Codigo, string Motivo)?>? ConferirDados { get; set; }

    /// <summary>Agent 0.5.0: <c>PORTAL_CONJUNTO_DE_DADOS</c> e <c>PORTAL_ESTRUTURA_DOS_DADOS</c> da automação da oferta.</summary>
    public Func<JsonObject, IReadOnlyDictionary<string, string>?> AmbienteDosDados { get; set; } = _ => null;

    /// <summary>
    /// Pastas de trabalho e prints cifrados de um núcleo anterior: nenhuma tentativa sobrevive a ele (o host de sessão
    /// derruba tudo quando o núcleo cai), e os prints sem a chave, que só existia na memória, são ilegíveis.
    /// </summary>
    private void ApagarSobras()
    {
        // Só o que está dentro: as duas pastas são do instalador, com a permissão dele, e o serviço não as recria na
        // pasta de dados (lá ele só lê).
        foreach (string pasta in new[] { "execucoes", "cifrados" }.Select(nome => Path.Combine(_config.PastaDeDados, nome)).Where(Directory.Exists))
        {
            try
            {
                foreach (string dentro in Directory.EnumerateDirectories(pasta))
                {
                    PacotesDeAutomacao.ApagarPasta(dentro);
                }

                foreach (string arquivo in Directory.EnumerateFiles(pasta))
                {
                    File.SetAttributes(arquivo, FileAttributes.Normal);
                    File.Delete(arquivo);
                }
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                _registro.Aviso("execucao.limpeza", "sobras de uma execução anterior não puderam ser apagadas agora", new { pasta, erro = ex.Message });
            }
        }
    }

    /// <summary>O núcleo liga a saída ao conectar (e a mantém: a fila é em disco).</summary>
    public void Ligar(ISaidaParaOPortal saida) => _saida = saida;

    public bool Executando => !_vagas.IsEmpty;

    /// <summary>Há execução desta automação (aceita esperando o commit, ou rodando) nesta máquina.</summary>
    public bool Executa(string chave) => _vagas.Values.Any(v => P.Texto(v.Oferta["automation"], "key") == chave);

    public bool PodeExecutar => _lancador.Conta is not null;

    /// <summary>A sessão que executa tem tela.</summary>
    public bool TemTela => _lancador.Conta?.Interativa == true;

    /// <summary>As tentativas em andamento, para o sinal de vida.</summary>
    public IReadOnlyList<string> Rodando => _vagas.Values.Where(v => v.Tentativa is not null).Select(v => v.Id).ToList();

    /// <summary>Os pools do sinal de vida: o que a máquina aguenta agora e quanto está em uso.</summary>
    public JsonObject Pools()
    {
        ContaDeExecucao? conta = _lancador.Conta;
        int tela = _vagas.Values.Count(v => v.Modo == ModoDaVaga.Tela);
        int navegador = _vagas.Values.Count(v => v.Modo == ModoDaVaga.Navegador);
        int fundo = _vagas.Values.Count(v => v.Modo == ModoDaVaga.SegundoPlano);
        int total = conta is null ? 0 : LimiteSimultaneas;
        return new JsonObject
        {
            ["interactive"] = Pool(conta?.Interativa == true ? 1 : 0, tela),
            ["browser"] = Pool(total, navegador),
            ["background"] = Pool(total, fundo),
        };

        static JsonObject Pool(int total, int usados) => new() { ["recommended_total"] = total, ["used"] = usados, ["reserved"] = 0 };
    }

    /// <summary><c>execution.offer</c>: devolve o <c>execution.accepted</c> ou o <c>execution.rejected</c> para a fila.</summary>
    public (string Tipo, JsonObject Payload)? Ofertar(JsonObject? oferta)
    {
        string? ofertaId = P.Texto(oferta, "execution_offer_id");
        string? tentativa = P.Texto(oferta, "execution_attempt_id");
        if (oferta is null || ofertaId is null || tentativa is null)
        {
            return null;
        }

        Limpar();
        if (_vagas.ContainsKey(tentativa))
        {
            return ("execution.accepted", Aceite(ofertaId, tentativa));
        }

        (string Codigo, string Motivo)? recusa = Admitir(oferta, out ModoDaVaga modo);
        if (recusa is { } r)
        {
            _registro.Info("execucao.oferta_recusada", "oferta recusada", new { tentativa, codigo = r.Codigo, motivo = r.Motivo });
            var payload = new JsonObject
            {
                ["execution_offer_id"] = ofertaId,
                ["execution_attempt_id"] = tentativa,
                ["rejection_code"] = r.Codigo,
                ["rejection_details"] = new JsonObject { ["motivo"] = r.Motivo },
                ["rejected_at"] = Tempo.Formatar(Agora()),
            };
            if (P.Texto(oferta, "task_execution_id") is { } tarefa)
            {
                payload["task_execution_id"] = tarefa;
            }

            return ("execution.rejected", payload);
        }

        _vagas[tentativa] = new Vaga(tentativa, modo, (JsonObject)oferta.DeepClone(), _relogio.GetUtcNow());
        _registro.Info("execucao.oferta_aceita", "oferta aceita; esperando o commit", new { tentativa, modo = modo.ToString() });
        return ("execution.accepted", Aceite(ofertaId, tentativa));
    }

    /// <summary><c>execution.commit</c>: a tentativa começa (uma vez só, mesmo com o commit repetido).</summary>
    public bool Commit(JsonObject? commit)
    {
        if (commit?.ContainsKey("offline_authorization") == true)
        {
            _registro.Aviso("execucao.commit_offline_indisponivel", "o início offline ainda não está habilitado",
                new { execution_attempt_id = commit["execution_attempt_id"]?.ToString() });
            return false;
        }
        string? tentativa = P.Texto(commit, "execution_attempt_id");
        if (commit is null || tentativa is null || !_vagas.TryGetValue(tentativa, out Vaga? vaga))
        {
            _registro.Aviso("execucao.commit_sem_oferta", "commit de uma oferta que esta máquina não aceitou", new { tentativa });
            return false;
        }

        lock (vaga)
        {
            if (vaga.Tentativa is not null)
            {
                return true;
            }

            ISaidaParaOPortal saida = _saida ?? throw new InvalidOperationException("commit sem conexão");
            ILancador lancador = EhLocal(vaga.Oferta) && _janela is not null ? _janela : _lancador;
            var execucao = new Tentativa(vaga.Oferta, (JsonObject)commit.DeepClone(), lancador, _pacotes, _python, saida, _config, _registro, _relogio,
                PedeAmbiente(vaga.Oferta), EhLocal(vaga.Oferta) ? null : AmbienteDosDados(vaga.Oferta));
            vaga.Tentativa = execucao;
            _ = Task.Run(async () =>
            {
                try
                {
                    await execucao.ExecutarAsync();
                }
                finally
                {
                    _vagas.TryRemove(tentativa, out _);
                }
            });
        }

        return true;
    }

    /// <summary><c>execution.cancel</c> (<c>agora</c> ou <c>apos_item</c>).</summary>
    public bool Cancelar(JsonObject? pedido)
    {
        string? tentativa = P.Texto(pedido, "execution_attempt_id");
        if (pedido is null || tentativa is null || !_vagas.TryGetValue(tentativa, out Vaga? vaga))
        {
            return false;
        }

        if (vaga.Tentativa is null)
        {
            // Aceita e ainda sem commit: só some.
            _vagas.TryRemove(tentativa, out _);
            return true;
        }

        vaga.Tentativa.Cancelar(P.Texto(pedido, "mode") == "apos_item", Tempo.Ler(P.Texto(pedido, "force_after")));
        return true;
    }

    internal string PararLocal(string id, string sid, string operador) =>
        _vagas.TryGetValue(id, out Vaga? vaga) && vaga.Tentativa is { } tentativa
            ? tentativa.PararLocal(sid, operador) : "encerrada";

    private (string Codigo, string Motivo)? Admitir(JsonObject oferta, out ModoDaVaga modo)
    {
        modo = ModoDa(P.Texto(oferta, "execution_mode"));
        if (_atualizando())
        {
            return ("AGENT_UPDATING", "o Agent desta máquina está trocando de versão");
        }

        bool local = EhLocal(oferta);
        // Os dados antes da versão: o motivo mais preciso (bloqueio, dados fora) vai na recusa.
        if (!local && ConferirDados?.Invoke(oferta) is { } dados)
        {
            return dados;
        }

        if (!local && ConferirVersao?.Invoke(oferta) is { } pendente)
        {
            return pendente;
        }

        ContaDeExecucao? conta = local ? _janela?.Conta : _lancador.Conta;
        if (conta is null)
        {
            return local
                ? ("LOCAL_NOT_CONFIRMED", "a janela do Portal Biason não está aberta nesta máquina")
                : ("CAPABILITY_UNAVAILABLE", "nenhuma sessão desta máquina está pronta para executar (host de sessão desconectado)");
        }

        if (oferta["required_capabilities"] is JsonArray exigidas)
        {
            foreach (JsonNode? exigida in exigidas)
            {
                string? chave = P.Texto(exigida, "key");
                if (chave is not null && !Presenca.CapacidadesDeExecucao.Contains(chave))
                {
                    return ("CAPABILITY_UNAVAILABLE", $"esta máquina não tem {chave}");
                }
            }
        }

        if (modo == ModoDaVaga.Tela && !conta.Interativa)
        {
            return ("INTERACTIVE_SESSION_UNAVAILABLE", "a sessão que executa nesta máquina não tem tela");
        }

        if (Testando())
        {
            return ("AGENT_OVERLOADED", "a máquina está rodando os testes de prontidão de uma versão");
        }

        bool telaOcupada = _vagas.Values.Any(v => v.Modo == ModoDaVaga.Tela);
        if (telaOcupada || (modo == ModoDaVaga.Tela && !_vagas.IsEmpty))
        {
            return ("AGENT_OVERLOADED", "uma automação de tela ocupa a máquina sozinha");
        }

        if (_vagas.Count >= LimiteSimultaneas)
        {
            return ("AGENT_OVERLOADED", $"a máquina já roda {LimiteSimultaneas} automações");
        }

        // Pasta local (Fase 5b): só com a confirmação da pessoa na janela; gasta por último, quando nada mais recusa.
        // Pasta assinada (Fase 5c): sem confirmação; a tentativa confere a assinatura e a janela, cada arquivo.
        if (local && !EhPastaAssinada(oferta) && !_janela!.UsarConfirmacao(P.Texto(oferta["automation"], "id") ?? ""))
        {
            return ("LOCAL_NOT_CONFIRMED", "ninguém confirmou o Rodar desta pasta local na janela desta máquina");
        }

        return null;
    }

    /// <summary>Pasta local assinada (Fase 5c): <c>automation.pasta_assinada</c> verdadeiro (só junto de <c>local</c>).</summary>
    internal static bool EhPastaAssinada(JsonObject? oferta) =>
        EhLocal(oferta) && oferta?["automation"]?["pasta_assinada"] is JsonValue valor && valor.TryGetValue(out bool assinada) && assinada;

    /// <summary>A oferta é de uma pasta local (Fase 5b): <c>automation.local</c> verdadeiro.</summary>
    internal static bool EhLocal(JsonObject? oferta) =>
        oferta?["automation"]?["local"] is JsonValue valor && valor.TryGetValue(out bool local) && local;

    private void Limpar()
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        foreach (Vaga vaga in _vagas.Values)
        {
            if (vaga.Tentativa is null && agora - vaga.AceitaEm > EsperaDoCommit)
            {
                _vagas.TryRemove(vaga.Id, out _);
            }
        }
    }

    private JsonObject Aceite(string ofertaId, string tentativa) => new()
    {
        ["execution_offer_id"] = ofertaId,
        ["execution_attempt_id"] = tentativa,
        ["accepted_at"] = Tempo.Formatar(Agora()),
    };

    private DateTimeOffset Agora() => _saida?.AgoraNoPortal() ?? _relogio.GetUtcNow();

    internal static ModoDaVaga ModoDa(string? modo) => modo switch
    {
        "interactive" or "tela" => ModoDaVaga.Tela,
        "browser" or "navegador" => ModoDaVaga.Navegador,
        _ => ModoDaVaga.SegundoPlano,
    };

    internal enum ModoDaVaga
    {
        Tela,
        Navegador,
        SegundoPlano,
    }

    private sealed class Vaga(string id, ModoDaVaga modo, JsonObject oferta, DateTimeOffset aceitaEm)
    {
        public string Id { get; } = id;

        public ModoDaVaga Modo { get; } = modo;

        public JsonObject Oferta { get; } = oferta;

        public DateTimeOffset AceitaEm { get; } = aceitaEm;

        public Tentativa? Tentativa { get; set; }
    }
}
