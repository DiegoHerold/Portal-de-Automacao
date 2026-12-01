using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO.Pipes;
using System.Security.Principal;
using Biason.Agent.Comum;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session;

public enum ResultadoDaConexao
{
    /// <summary>O pipe não existe (o núcleo não está de pé) ou não respondeu a tempo.</summary>
    ServidorAusente,

    /// <summary>Quem está do outro lado não é o núcleo (dono ou token não conferem): nada foi mandado.</summary>
    ServidorNaoConfiavel,

    /// <summary>O núcleo recusou o <c>ola</c> (ou fechou sem responder).</summary>
    RecusadoPeloNucleo,

    /// <summary>Esteve conectado e a conexão acabou (núcleo caiu, silêncio, linha inválida).</summary>
    Encerrada,
}

/// <summary>
/// O host de sessão: conecta ao pipe do núcleo, confere o servidor, se apresenta e lança o que o núcleo pedir, cada
/// processo no seu Job Object. Se a conexão cair, encerra tudo o que lançou (nenhuma automação fica órfã), sem avisar
/// ninguém (o núcleo não está lá), e tenta de novo com espera crescente.
/// </summary>
public sealed class HostDaSessao : IAsyncDisposable
{
    private readonly ConfiguracaoDoHost _config;
    private readonly Registro? _registro;
    private readonly PastasPermitidas _pastas;
    private readonly MonitorDeJobs _monitor = new();
    private readonly ConcurrentDictionary<string, Execucao> _execucoes = new(StringComparer.Ordinal);
    private readonly SecurityIdentifier _usuario;
    private readonly int _sessao;
    private readonly CancellationTokenSource _descartar = new();
    private int _descartado;

    public HostDaSessao(ConfiguracaoDoHost config, Registro? registro = null)
    {
        ArgumentNullException.ThrowIfNull(config);
        _config = config;
        _registro = registro;
        _pastas = new PastasPermitidas(config.PastasPermitidas);
        using WindowsIdentity atual = WindowsIdentity.GetCurrent();
        _usuario = atual.User ?? throw new InvalidOperationException("processo sem usuário");
        using Process processo = Process.GetCurrentProcess();
        _sessao = processo.SessionId;
    }

    /// <summary>Os PIDs principais das execuções em andamento.</summary>
    public IReadOnlyCollection<int> PidsEmExecucao => [.. _execucoes.Values.Select(e => e.Pid)];

    /// <summary>Conecta, atende e reconecta até <paramref name="cancelar"/>.</summary>
    public async Task RodarAsync(CancellationToken cancelar)
    {
        TimeSpan espera = _config.EsperaMinima;
        while (!cancelar.IsCancellationRequested)
        {
            ResultadoDaConexao resultado = await ConectarUmaVezAsync(cancelar).ConfigureAwait(false);
            if (resultado == ResultadoDaConexao.Encerrada)
            {
                espera = _config.EsperaMinima;
            }

            try
            {
                await Task.Delay(espera, cancelar).ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
                return;
            }

            espera = TimeSpan.FromTicks(Math.Min(espera.Ticks * 2, _config.EsperaMaxima.Ticks));
        }
    }

    /// <summary>Uma conexão inteira: conecta, confere, se apresenta e atende até cair.</summary>
    public async Task<ResultadoDaConexao> ConectarUmaVezAsync(CancellationToken cancelar)
    {
        using var ligado = CancellationTokenSource.CreateLinkedTokenSource(cancelar, _descartar.Token);
        CancellationToken token = ligado.Token;
        var pipe = new NamedPipeClientStream(
            ".",
            _config.NomeDoPipe,
            PipeDirection.InOut,
            PipeOptions.Asynchronous,
            TokenImpersonationLevel.Identification);
        await using CanalDeLinhas canal = new(pipe);
        try
        {
            await pipe.ConnectAsync(TimeSpan.FromSeconds(2), token).ConfigureAwait(false);
        }
        catch (Exception ex) when (ex is TimeoutException or IOException or UnauthorizedAccessException or OperationCanceledException)
        {
            return ResultadoDaConexao.ServidorAusente;
        }

        VerificacaoDoServidor.Resultado verificacao = VerificacaoDoServidor.Conferir(pipe, _config.ServidoresEsperados);
        if (!verificacao.Confiavel)
        {
            _registro?.Erro("sessao.servidor_recusado", "o servidor do pipe não é o núcleo do Portal Biason", new
            {
                motivo = verificacao.Motivo,
                pid = verificacao.Pid,
                dono = verificacao.Dono,
            });
            return ResultadoDaConexao.ServidorNaoConfiavel;
        }

        try
        {
            using var espera = CancellationTokenSource.CreateLinkedTokenSource(token);
            espera.CancelAfter(TimeSpan.FromSeconds(10));
            await canal.EnviarAsync(
                new MensagemOla
                {
                    Versao = ProtocoloDaSessao.Versao,
                    UsuarioSid = _usuario.Value,
                    SessaoWindows = _sessao,
                    Interativa = Environment.UserInteractive,
                },
                espera.Token).ConfigureAwait(false);
            MensagemDaSessao? resposta = await canal.LerAsync(espera.Token).ConfigureAwait(false);
            if (resposta is not MensagemOk)
            {
                _registro?.Aviso("sessao.recusado", "o núcleo recusou o host", new { motivo = (resposta as MensagemErro)?.Motivo });
                return ResultadoDaConexao.RecusadoPeloNucleo;
            }
        }
#pragma warning disable CA1031 // Qualquer falha na apresentação: tenta de novo depois.
        catch (Exception ex)
#pragma warning restore CA1031
        {
            _registro?.Aviso("sessao.recusado", "a apresentação ao núcleo falhou", new { erro = ex.GetType().Name });
            return ResultadoDaConexao.RecusadoPeloNucleo;
        }

        _registro?.Info("sessao.conectado", "conectado ao núcleo", new { sessao = _sessao, servidor = verificacao.Motivo });
        await AtenderAsync(canal, token).ConfigureAwait(false);
        return ResultadoDaConexao.Encerrada;
    }

    private async Task AtenderAsync(CanalDeLinhas canal, CancellationToken cancelar)
    {
        using var conexao = CancellationTokenSource.CreateLinkedTokenSource(cancelar);
        Task vivo = canal.ManterVivoAsync(_config.IntervaloDoVivo, _config.SilencioMaximo, conexao);
        try
        {
            while (!conexao.IsCancellationRequested)
            {
                MensagemDaSessao? mensagem = await canal.LerAsync(conexao.Token).ConfigureAwait(false);
                if (mensagem is null)
                {
                    break;
                }

                switch (mensagem)
                {
                    case MensagemLancar lancar:
                        _ = Task.Run(() => LancarAsync(canal, lancar, conexao.Token), CancellationToken.None);
                        break;
                    case MensagemParar parar:
                        if (_execucoes.TryGetValue(parar.Id, out Execucao? execucao))
                        {
                            _registro?.Info("sessao.parar", "núcleo pediu para parar", new { id = parar.Id });
                            execucao.Encerrar(MotivoDoTermino.Parado);
                        }

                        break;
                    default:
                        break;
                }
            }
        }
#pragma warning disable CA1031 // Linha grande demais, JSON inválido, pipe quebrado: a conexão cai, e só.
        catch (Exception ex)
#pragma warning restore CA1031
        {
            if (!conexao.IsCancellationRequested)
            {
                _registro?.Aviso("sessao.conexao_caiu", "a conexão com o núcleo caiu", new { erro = ex.GetType().Name });
            }
        }
        finally
        {
            await conexao.CancelAsync().ConfigureAwait(false);
            await vivo.ConfigureAwait(false);
            EncerrarTudo("a conexão com o núcleo acabou");
        }
    }

    private async Task LancarAsync(CanalDeLinhas canal, MensagemLancar pedido, CancellationToken conexao)
    {
        Execucao execucao;
        try
        {
            if (_execucoes.ContainsKey(pedido.Id))
            {
                throw new RecusaDoLancamento(CodigosDeFalha.PedidoInvalido, "já existe uma execução com esse id");
            }

            execucao = Execucao.Criar(pedido, _pastas, _monitor);
        }
        catch (RecusaDoLancamento recusa)
        {
            // Sem argumentos nem ambiente no log: podem ter dado de cliente.
            _registro?.Aviso("sessao.nao_lancou", "lançamento recusado", new { id = pedido.Id, codigo = recusa.Codigo, detalhe = recusa.Message });
            await EnviarSemFalharAsync(canal, new MensagemFalhou { Id = pedido.Id, Codigo = recusa.Codigo, Detalhe = recusa.Message }, conexao).ConfigureAwait(false);
            return;
        }

        if (!_execucoes.TryAdd(pedido.Id, execucao) || conexao.IsCancellationRequested)
        {
            execucao.Dispose();
            _execucoes.TryRemove(new KeyValuePair<string, Execucao>(pedido.Id, execucao));
            return;
        }

        try
        {
            // O lancado sai com o processo ainda suspenso: nenhuma linha de saída chega antes dele.
            await canal.EnviarAsync(new MensagemLancado { Id = pedido.Id, Pid = execucao.Pid }, conexao).ConfigureAwait(false);
        }
#pragma warning disable CA1031 // Sem conexão: o processo suspenso morre com o job.
        catch (Exception)
#pragma warning restore CA1031
        {
            Remover(execucao);
            return;
        }

        _registro?.Info("sessao.lancado", "processo lançado", new
        {
            id = pedido.Id,
            pid = execucao.Pid,
            executavel = pedido.Executavel,
            memoria_mb = pedido.Limites.MemoriaMb,
            processos = pedido.Limites.Processos,
            tempo_maximo_s = pedido.Limites.TempoMaximoS,
            janela = pedido.Janela,
        });
        execucao.Iniciar(
            saida => canal.EnviarAsync(saida, conexao),
            async terminou =>
            {
                _registro?.Info("sessao.terminou", "processo terminou", new { id = terminou.Id, codigo = terminou.CodigoDeSaida, motivo = terminou.Motivo.ToString() });
                await canal.EnviarAsync(terminou, conexao).ConfigureAwait(false);
            },
            Remover);
    }

    private void Remover(Execucao execucao)
    {
        _execucoes.TryRemove(new KeyValuePair<string, Execucao>(execucao.Id, execucao));
        execucao.Dispose();
    }

    private static async Task EnviarSemFalharAsync(CanalDeLinhas canal, MensagemDaSessao mensagem, CancellationToken cancelar)
    {
        try
        {
            await canal.EnviarAsync(mensagem, cancelar).ConfigureAwait(false);
        }
#pragma warning disable CA1031 // Sem conexão: não há a quem avisar.
        catch (Exception)
#pragma warning restore CA1031
        {
        }
    }

    /// <summary>Fecha todos os jobs (o Windows mata as árvores). Ninguém é avisado: o núcleo não está lá.</summary>
    private void EncerrarTudo(string motivo)
    {
        foreach (Execucao execucao in _execucoes.Values)
        {
            _registro?.Aviso("sessao.encerrado", "processo encerrado junto com a conexão", new { id = execucao.Id, pid = execucao.Pid, motivo });
            Remover(execucao);
        }
    }

    public async ValueTask DisposeAsync()
    {
        if (Interlocked.Exchange(ref _descartado, 1) != 0)
        {
            return;
        }

        await _descartar.CancelAsync().ConfigureAwait(false);
        EncerrarTudo("o host está fechando");
        _monitor.Dispose();
        _descartar.Dispose();
    }
}
