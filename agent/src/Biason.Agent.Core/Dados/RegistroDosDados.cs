using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>O bloqueio de gravação dos dados de uma automação nesta máquina.</summary>
/// <param name="Origem"><c>pedido</c> (o passo <c>bloquear</c>) ou <c>estado_desejado</c> (<c>dados.bloqueio</c>).</param>
public sealed record BloqueioDosDados(string Chave, string Motivo, string? Conjunto, DateTimeOffset Desde, string Origem);

/// <summary>A última conferência dos dados de uma automação (a rotina <c>validar</c>), com a identidade esperada.</summary>
/// <param name="Motivo">Na falha, o motivo do contrato (<c>dados:sem_dados</c>, <c>dados:identidade</c>, <c>dados:estrutura</c>).</param>
public sealed record ValidacaoDosDados(string Chave, string Identidade, bool Ok, string? Motivo, string? Codigo, DateTimeOffset Em);

/// <summary>Um passo de <c>agent.dados.pedido</c> que esta máquina começou; <see cref="Final"/> é o andamento final, quando terminou.</summary>
public sealed record PassoDosDados(string Passo, string OperacaoId, string Chave, JsonObject Inicio, JsonObject? Final, DateTimeOffset Em);

/// <summary>
/// O registro local dos dados das automações (<c>estado\dados.json</c>, só o serviço): os bloqueios de gravação (sobrevivem
/// a reinício), a última conferência de cada automação e cada passo pedido pelo Portal com o andamento final (o mesmo
/// passo pedido de novo recebe o mesmo andamento, sem rodar de novo).
/// <para>
/// Um JSON gravado inteiro de uma vez (<see cref="ArquivoAtomico"/>), como os outros registros de <c>estado\</c>
/// (<c>implantacoes.json</c>, <c>recursos.json</c>): é pequeno, muda pouco e vale desde a partida do núcleo, antes de a
/// fila (<c>fila.db</c>, aberta só enquanto o núcleo trabalha) existir. Ilegível: vai para <c>dados.json.ilegivel</c> e o
/// registro recomeça vazio (o estado desejado traz o bloqueio de novo na próxima revisão).
/// </para>
/// </summary>
public sealed class RegistroDosDados
{
    public const string Arquivo = "dados.json";

    /// <summary>Passos guardados no máximo (os mais antigos saem) e por quanto tempo.</summary>
    public const int MaximoDePassos = 500;

    public static readonly TimeSpan GuardarPassos = TimeSpan.FromDays(30);

    private readonly string? _arquivo;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly Lock _trava = new();
    private readonly Dictionary<string, BloqueioDosDados> _bloqueios = new(StringComparer.Ordinal);
    private readonly Dictionary<string, ValidacaoDosDados> _validacoes = new(StringComparer.Ordinal);
    private readonly Dictionary<string, PassoDosDados> _passos = new(StringComparer.Ordinal);

    /// <param name="pastaDoEstado"><c>null</c>: só na memória (testes).</param>
    public RegistroDosDados(string? pastaDoEstado, Registro registro, TimeProvider relogio)
    {
        _arquivo = pastaDoEstado is null ? null : Path.Combine(pastaDoEstado, Arquivo);
        _registro = registro;
        _relogio = relogio;
        Ler();
    }

    public BloqueioDosDados? Bloqueio(string chave)
    {
        lock (_trava)
        {
            return _bloqueios.GetValueOrDefault(chave);
        }
    }

    /// <summary>Algum bloqueio da chave ou de outra automação do mesmo conjunto.</summary>
    public BloqueioDosDados? BloqueioDe(string chave, string? conjunto)
    {
        lock (_trava)
        {
            return _bloqueios.GetValueOrDefault(chave)
                   ?? (conjunto is null ? null : _bloqueios.Values.FirstOrDefault(b => b.Conjunto == conjunto));
        }
    }

    public IReadOnlyList<BloqueioDosDados> Bloqueios()
    {
        lock (_trava)
        {
            return _bloqueios.Values.ToList();
        }
    }

    /// <summary>Grava (ou troca) o bloqueio da chave e devolve o que havia antes.</summary>
    public BloqueioDosDados? Bloquear(string chave, string motivo, string? conjunto, string origem)
    {
        lock (_trava)
        {
            BloqueioDosDados? antes = _bloqueios.GetValueOrDefault(chave);
            _bloqueios[chave] = new BloqueioDosDados(chave, motivo, conjunto, antes?.Motivo == motivo ? antes.Desde : _relogio.GetUtcNow(), origem);
            Gravar();
            return antes;
        }
    }

    /// <summary>Tira o bloqueio da chave e devolve o que havia.</summary>
    public BloqueioDosDados? Desbloquear(string chave)
    {
        lock (_trava)
        {
            if (!_bloqueios.Remove(chave, out BloqueioDosDados? antes))
            {
                return null;
            }

            Gravar();
            return antes;
        }
    }

    /// <summary>Volta o bloqueio da chave ao que era (um <c>bloquear</c> que não conseguiu esperar as execuções).</summary>
    public void Voltar(string chave, BloqueioDosDados? antes)
    {
        lock (_trava)
        {
            if (antes is null)
            {
                _bloqueios.Remove(chave);
            }
            else
            {
                _bloqueios[chave] = antes;
            }

            Gravar();
        }
    }

    public ValidacaoDosDados? Validacao(string chave)
    {
        lock (_trava)
        {
            return _validacoes.GetValueOrDefault(chave);
        }
    }

    public void GuardarValidacao(ValidacaoDosDados validacao)
    {
        lock (_trava)
        {
            if (_validacoes.TryGetValue(validacao.Chave, out ValidacaoDosDados? antes)
                && antes with { Em = validacao.Em } == validacao)
            {
                return; // igual: o disco não muda a cada volta da implantação
            }

            _validacoes[validacao.Chave] = validacao;
            Gravar();
        }
    }

    public PassoDosDados? Passo(string passo)
    {
        lock (_trava)
        {
            return _passos.GetValueOrDefault(passo);
        }
    }

    /// <summary>Guarda o começo de um passo (antes de rodar): se o núcleo cair no meio, a próxima partida sabe.</summary>
    public void Comecar(string passo, string operacaoId, string chave, JsonObject inicio)
    {
        lock (_trava)
        {
            _passos[passo] = new PassoDosDados(passo, operacaoId, chave, (JsonObject)inicio.DeepClone(), null, _relogio.GetUtcNow());
            Aparar();
            Gravar();
        }
    }

    public void Terminar(string passo, JsonObject final)
    {
        lock (_trava)
        {
            if (_passos.TryGetValue(passo, out PassoDosDados? comecado))
            {
                _passos[passo] = comecado with { Final = (JsonObject)final.DeepClone(), Em = _relogio.GetUtcNow() };
            }
            else
            {
                _passos[passo] = new PassoDosDados(passo, P.Texto(final, "operacao_id") ?? "", P.Texto(final, "chave") ?? "",
                    (JsonObject)final.DeepClone(), (JsonObject)final.DeepClone(), _relogio.GetUtcNow());
            }

            Aparar();
            Gravar();
        }
    }

    /// <summary>Os passos começados e sem fim (o núcleo anterior caiu no meio deles).</summary>
    public IReadOnlyList<PassoDosDados> SemFim()
    {
        lock (_trava)
        {
            return _passos.Values.Where(p => p.Final is null).ToList();
        }
    }

    private void Aparar()
    {
        DateTimeOffset limite = _relogio.GetUtcNow() - GuardarPassos;
        foreach (PassoDosDados velho in _passos.Values.Where(p => p.Em < limite && p.Final is not null).ToList())
        {
            _passos.Remove(velho.Passo);
        }

        foreach (PassoDosDados excesso in _passos.Values.OrderBy(p => p.Em).Take(Math.Max(0, _passos.Count - MaximoDePassos)).ToList())
        {
            _passos.Remove(excesso.Passo);
        }
    }

    // Quem chama já está com a trava.
    private void Gravar()
    {
        if (_arquivo is null)
        {
            return;
        }

        var bloqueios = new JsonObject();
        foreach (BloqueioDosDados b in _bloqueios.Values.OrderBy(b => b.Chave, StringComparer.Ordinal))
        {
            bloqueios[b.Chave] = new JsonObject
            {
                ["motivo"] = b.Motivo,
                ["conjunto"] = b.Conjunto,
                ["desde"] = Tempo.Formatar(b.Desde),
                ["origem"] = b.Origem,
            };
        }

        var validacoes = new JsonObject();
        foreach (ValidacaoDosDados v in _validacoes.Values.OrderBy(v => v.Chave, StringComparer.Ordinal))
        {
            validacoes[v.Chave] = new JsonObject
            {
                ["identidade"] = v.Identidade,
                ["ok"] = v.Ok,
                ["motivo"] = v.Motivo,
                ["codigo"] = v.Codigo,
                ["em"] = Tempo.Formatar(v.Em),
            };
        }

        var passos = new JsonObject();
        foreach (PassoDosDados p in _passos.Values.OrderBy(p => p.Em))
        {
            passos[p.Passo] = new JsonObject
            {
                ["operacao_id"] = p.OperacaoId,
                ["chave"] = p.Chave,
                ["inicio"] = p.Inicio.DeepClone(),
                ["final"] = p.Final?.DeepClone(),
                ["em"] = Tempo.Formatar(p.Em),
            };
        }

        try
        {
            ArquivoAtomico.GravarTexto(_arquivo, new JsonObject
            {
                ["formato"] = "biason-dados-local/1",
                ["bloqueios"] = bloqueios,
                ["validacoes"] = validacoes,
                ["passos"] = passos,
            }.ToJsonString());
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Fica na memória; a próxima mudança tenta gravar de novo.
            _registro.Erro("dados.registro_nao_gravado", "não deu para gravar o registro local dos dados", new { arquivo = _arquivo, erro = ex.Message });
        }
    }

    private void Ler()
    {
        if (_arquivo is null || !File.Exists(_arquivo))
        {
            return;
        }

        try
        {
            if (JsonNode.Parse(File.ReadAllText(_arquivo), documentOptions: new JsonDocumentOptions { MaxDepth = 64 }) is not JsonObject raiz)
            {
                throw new JsonException("não é um objeto");
            }

            foreach ((string chave, JsonNode? no) in raiz["bloqueios"] as JsonObject ?? [])
            {
                if (P.Texto(no, "motivo") is { } motivo && Tempo.Ler(P.Texto(no, "desde")) is { } desde)
                {
                    _bloqueios[chave] = new BloqueioDosDados(chave, motivo, P.Texto(no, "conjunto"), desde, P.Texto(no, "origem") ?? "pedido");
                }
            }

            foreach ((string chave, JsonNode? no) in raiz["validacoes"] as JsonObject ?? [])
            {
                if (P.Texto(no, "identidade") is { } identidade && no?["ok"] is JsonValue ok && ok.TryGetValue(out bool valido)
                    && Tempo.Ler(P.Texto(no, "em")) is { } em)
                {
                    _validacoes[chave] = new ValidacaoDosDados(chave, identidade, valido, P.Texto(no, "motivo"), P.Texto(no, "codigo"), em);
                }
            }

            foreach ((string passo, JsonNode? no) in raiz["passos"] as JsonObject ?? [])
            {
                if (no?["inicio"] is JsonObject inicio && Tempo.Ler(P.Texto(no, "em")) is { } em)
                {
                    _passos[passo] = new PassoDosDados(passo, P.Texto(no, "operacao_id") ?? "", P.Texto(no, "chave") ?? "",
                        (JsonObject)inicio.DeepClone(), no["final"] is JsonObject final ? (JsonObject)final.DeepClone() : null, em);
                }
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or InvalidOperationException)
        {
            _registro.Erro("dados.registro_ilegivel", "o registro local dos dados está ilegível; recomeça vazio (o estado desejado traz os bloqueios de novo)",
                new { arquivo = _arquivo, erro = ex.Message });
            try
            {
                File.Copy(_arquivo, _arquivo + ".ilegivel", overwrite: true);
            }
            catch (Exception ex2) when (ex2 is IOException or UnauthorizedAccessException)
            {
                // Só o diagnóstico.
            }

            _bloqueios.Clear();
            _validacoes.Clear();
            _passos.Clear();
        }
    }
}
