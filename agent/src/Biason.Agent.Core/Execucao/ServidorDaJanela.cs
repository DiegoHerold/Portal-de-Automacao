using System.Collections.Concurrent;
using System.IO.Pipes;
using System.Security.Principal;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Comum.Sessao;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Execucao;

/// <summary>Quem lança as pastas locais (Fase 5b): a janela do Portal Biason, depois que a pessoa confirmou o Rodar.</summary>
public interface IJanelaLocal : ILancador
{
    /// <summary>
    /// Gasta a confirmação que a pessoa deu na janela para esta automação local (vale uma vez, por
    /// <see cref="ServidorDaJanela.ValidadeDaConfirmacao"/>). Sem ela, o Agent recusa a oferta: o Portal nunca manda rodar
    /// código sem assinatura sozinho.
    /// </summary>
    bool UsarConfirmacao(string automationId);
}

/// <summary>
/// O pipe da janela (<c>PortalBiason.Janela</c>, Fase 5b). Só as contas que executam conectam (a mesma ACL e a mesma
/// conferência pelo token do pipe da sessão). Linhas JSON com <c>tipo</c>:
/// <list type="bullet">
/// <item>janela → núcleo: <c>ola {versao}</c>, <c>confirmar {automation_id}</c>, <c>lancado {id, pid}</c>,
/// <c>falhou {id, motivo}</c>, <c>saida {id, erro, texto}</c>, <c>terminou {id, codigo, motivo}</c>.</item>
/// <item>núcleo → janela: <c>ok</c>, <c>confirmado {automation_id}</c>, <c>rodar {id, automation_id, pasta_de_trabalho,
/// ambiente, tempo_maximo_s, janela}</c>, <c>parar {id}</c>.</item>
/// </list>
/// O núcleo nunca manda caminho de código nem comando: a janela roda o que a pessoa confirmou (a pasta e o comando que
/// ela viu). Uma janela por vez; a mais nova substitui a anterior.
/// </summary>
public sealed class ServidorDaJanela : IJanelaLocal, IAsyncDisposable
{
    public const int Versao = 1;
    public const int TamanhoMaximoDaLinha = 64 * 1024;

    public static readonly TimeSpan ValidadeDaConfirmacao = TimeSpan.FromMinutes(2);
    public static readonly TimeSpan EsperaDoLancamento = TimeSpan.FromSeconds(60);
    public static readonly TimeSpan EsperaDoOla = TimeSpan.FromSeconds(10);

    /// <summary>Depois de pedir para parar, isto até dar a árvore por encerrada mesmo sem resposta da janela.</summary>
    public static readonly TimeSpan EsperaDoParar = TimeSpan.FromSeconds(15);

    private readonly string _nome;
    private readonly HashSet<SecurityIdentifier> _permitidos;
    private readonly PipeSecurity _seguranca;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;
    private readonly ConcurrentDictionary<string, DateTimeOffset> _confirmadas = new(StringComparer.Ordinal);
    private readonly ConcurrentDictionary<string, Rodada> _rodadas = new(StringComparer.Ordinal);
    private readonly CancellationTokenSource _parar = new();
    private Conexao? _conexao;
    private Task? _laco;

    internal LeituraDaJanela? Leitura { get; set; }

    public ServidorDaJanela(string nome, IEnumerable<SecurityIdentifier> permitidos, SecurityIdentifier? dono, Registro registro, TimeProvider relogio)
    {
        _nome = nome;
        _permitidos = [.. permitidos];
        using WindowsIdentity eu = WindowsIdentity.GetCurrent();
        _seguranca = SegurancaDoPipe.Montar(dono ?? eu.User!, _permitidos);
        _registro = registro;
        _relogio = relogio;
    }

    public ContaDeExecucao? Conta => Volatile.Read(ref _conexao) is { } conexao ? new ContaDeExecucao(conexao.Sid, Interativa: true) : null;

    public Task IniciarAsync(CancellationToken cancelamento)
    {
        CancellationTokenSource junto = CancellationTokenSource.CreateLinkedTokenSource(cancelamento, _parar.Token);
        _laco = Task.Run(() => EsperarJanelasAsync(junto.Token), CancellationToken.None);
        return Task.CompletedTask;
    }

    public bool UsarConfirmacao(string automationId)
    {
        DateTimeOffset agora = _relogio.GetUtcNow();
        foreach ((string id, DateTimeOffset vence) in _confirmadas)
        {
            if (vence < agora)
            {
                _confirmadas.TryRemove(id, out _);
            }
        }

        return _confirmadas.TryRemove(automationId, out DateTimeOffset validade) && validade >= agora;
    }

    public async Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pedido);
        Conexao conexao = Volatile.Read(ref _conexao) ?? throw new FalhaAoLancar("JANELA_FECHADA", "a janela do Portal Biason não está aberta nesta máquina");
        if (pedido.PastaLocal is null)
        {
            throw new FalhaAoLancar("PEDIDO_INVALIDO", "só pasta local roda pela janela");
        }

        var rodada = new Rodada(pedido.Id, conexao, aoSair, this);
        _rodadas[pedido.Id] = rodada;
        var ambiente = new JsonObject();
        foreach ((string chave, string valor) in pedido.Ambiente)
        {
            ambiente[chave] = valor;
        }

        await conexao.EnviarAsync(new JsonObject
        {
            ["tipo"] = "rodar",
            ["id"] = pedido.Id,
            ["automation_id"] = pedido.PastaLocal,
            ["pasta_de_trabalho"] = pedido.PastaDeTrabalho,
            ["ambiente"] = ambiente,
            ["tempo_maximo_s"] = pedido.TempoMaximoSegundos,
            ["janela"] = pedido.Janela,
            ["assinada"] = pedido.PastaAssinada?.DeepClone(),
        }, cancelamento);
        using var espera = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
        espera.CancelAfter(EsperaDoLancamento);
        try
        {
            await rodada.Lancou.Task.WaitAsync(espera.Token);
        }
        catch (OperationCanceledException)
        {
            _rodadas.TryRemove(pedido.Id, out _);
            throw new FalhaAoLancar("SEM_RESPOSTA", "a janela não disse se lançou a pasta local");
        }
        catch (FalhaAoLancar)
        {
            _rodadas.TryRemove(pedido.Id, out _);
            throw;
        }

        _registro.Info("janela.lancado", "pasta local lançada pela janela", new { tentativa = pedido.Id, pid = rodada.Pid });
        return rodada;
    }

    public async ValueTask DisposeAsync()
    {
        await _parar.CancelAsync();
        Volatile.Read(ref _conexao)?.Fechar();
        if (_laco is not null)
        {
            try
            {
                await _laco;
            }
            catch (Exception)
            {
                // Já está encerrando.
            }
        }

        _parar.Dispose();
    }

    private async Task EsperarJanelasAsync(CancellationToken parar)
    {
        bool primeira = true;
        while (!parar.IsCancellationRequested)
        {
            NamedPipeServerStream pipe;
            try
            {
                pipe = SegurancaDoPipe.CriarInstancia(_nome, _seguranca, primeira, maximoDeInstancias: 2);
                primeira = false;
            }
            catch (IOException ex)
            {
                _registro.Aviso("janela.pipe", "o pipe da janela não abriu; tento de novo", new { erro = ex.Message });
                await Esperar(TimeSpan.FromSeconds(5), parar);
                continue;
            }

            try
            {
                await pipe.WaitForConnectionAsync(parar);
            }
            catch (Exception ex) when (ex is OperationCanceledException or IOException)
            {
                await pipe.DisposeAsync();
                if (ex is IOException)
                {
                    continue;
                }

                return;
            }

            _ = Task.Run(() => AtenderAsync(pipe, parar), CancellationToken.None);
        }
    }

    private async Task AtenderAsync(NamedPipeServerStream pipe, CancellationToken parar)
    {
        var canal = new CanalDeLinhas(pipe, TamanhoMaximoDaLinha);
        Conexao? conexao = null;
        try
        {
            using (var espera = CancellationTokenSource.CreateLinkedTokenSource(parar))
            {
                espera.CancelAfter(EsperaDoOla);
                JsonObject? ola = Ler(await canal.LerLinhaAsync(espera.Token));
                if (P.Texto(ola, "tipo") != "ola" || Numero(ola, "versao") != Versao)
                {
                    return;
                }
            }

            // Só depois de ler dá para pegar o token do cliente.
            (SecurityIdentifier usuario, int sessao) = SegurancaDoPipe.IdentificarCliente(pipe);
            if (!_permitidos.Contains(usuario))
            {
                _registro.Aviso("janela.recusada", "conta não permitida no pipe da janela", new { usuario = usuario.Value, sessao });
                return;
            }

            conexao = new Conexao(pipe, usuario.Value);
            await conexao.EnviarAsync(new JsonObject { ["tipo"] = "ok" }, parar);
            Conexao? anterior = Interlocked.Exchange(ref _conexao, conexao);
            anterior?.Fechar();
            _registro.Info("janela.conectada", "a janela do Portal Biason conectou", new { usuario = usuario.Value, sessao });
            while (!parar.IsCancellationRequested)
            {
                JsonObject? mensagem = Ler(await canal.LerLinhaAsync(parar));
                if (mensagem is null)
                {
                    break;
                }

                await TratarAsync(conexao, mensagem, parar);
            }
        }
        catch (Exception ex) when (ex is IOException or OperationCanceledException or UnauthorizedAccessException or JsonException or DecoderFallbackException or ObjectDisposedException)
        {
            // A janela fechou (ou mandou o que não devia): a conexão acaba.
        }
        finally
        {
            if (conexao is not null)
            {
                Interlocked.CompareExchange(ref _conexao, null, conexao);
                foreach (Rodada rodada in _rodadas.Values.Where(r => ReferenceEquals(r.Conexao, conexao)))
                {
                    // A janela fechou com a pasta rodando: a janela encerra o que lançou ao fechar; aqui a tentativa acaba.
                    rodada.Terminar(new Termino(null, MotivoDoTermino.HostCaiu));
                }

                _registro.Info("janela.desconectada", "a janela do Portal Biason desconectou", new { });
            }

            await canal.DisposeAsync();
            await pipe.DisposeAsync();
        }
    }

    private async Task TratarAsync(Conexao conexao, JsonObject mensagem, CancellationToken parar)
    {
        string? tipo = P.Texto(mensagem, "tipo");
        string? acao = P.Texto(mensagem, "acao");
        if ((tipo == ProtocoloDeLeituraDaJanela.Pedido && acao != "parar"
            || tipo == ProtocoloDeLeituraDaJanela.Parada && acao == "parar")
            && P.Texto(mensagem, "id") is { Length: 32 } correlacao)
        {
            JsonObject resposta = Leitura is { } leitura
                ? await leitura.ConsultarAsync(conexao.Sid, mensagem, parar)
                : new JsonObject { ["estado"] = "indisponivel" };
            resposta["tipo"] = ProtocoloDeLeituraDaJanela.Resposta;
            resposta["id"] = correlacao;
            await conexao.EnviarAsync(resposta, parar);
            return;
        }
        if (tipo == "confirmar")
        {
            string? automacao = P.Texto(mensagem, "automation_id");
            if (automacao is null || automacao.Length is 0 or > 40 || !automacao.All(char.IsAsciiDigit))
            {
                return;
            }

            _confirmadas[automacao] = _relogio.GetUtcNow() + ValidadeDaConfirmacao;
            _registro.Info("janela.confirmado", "a pessoa confirmou o Rodar de uma pasta local", new { automation_id = automacao });
            await conexao.EnviarAsync(new JsonObject { ["tipo"] = "confirmado", ["automation_id"] = automacao }, parar);
            return;
        }

        string? id = P.Texto(mensagem, "id");
        if (id is null || !_rodadas.TryGetValue(id, out Rodada? rodada) || !ReferenceEquals(rodada.Conexao, conexao))
        {
            return;
        }

        switch (tipo)
        {
            case "lancado" when Numero(mensagem, "pid") is { } pid and > 0:
                rodada.Pid = (int)pid;
                rodada.Lancou.TrySetResult();
                break;
            case "falhou":
                string motivo = P.Texto(mensagem, "motivo") ?? "a janela não lançou a pasta local";
                rodada.Lancou.TrySetException(new FalhaAoLancar("FALHA_AO_CRIAR", motivo.Length > 400 ? motivo[..400] : motivo));
                break;
            case "saida":
                string texto = P.Texto(mensagem, "texto") ?? "";
                rodada.AoSair(new LinhaDeSaida(mensagem["erro"] is JsonValue erro && erro.TryGetValue(out bool e) && e, texto.Length > 4000 ? texto[..4000] : texto));
                break;
            case "terminou":
                MotivoDoTermino motivoDoTermino = P.Texto(mensagem, "motivo") switch
                {
                    "parado" => MotivoDoTermino.Parado,
                    "tempo" => MotivoDoTermino.Tempo,
                    _ => MotivoDoTermino.Normal,
                };
                rodada.Terminar(new Termino(Numero(mensagem, "codigo") is { } codigo ? (int)codigo : null, motivoDoTermino));
                break;
        }
    }

    private void Esquecer(string id) => _rodadas.TryRemove(id, out _);

    private static JsonObject? Ler(string? linha) => linha is null ? null : JsonNode.Parse(linha) as JsonObject;

    private static long? Numero(JsonObject? objeto, string campo) =>
        objeto?[campo] is JsonValue valor && valor.TryGetValue(out long numero) ? numero : null;

    private static async Task Esperar(TimeSpan tempo, CancellationToken parar)
    {
        try
        {
            await Task.Delay(tempo, parar);
        }
        catch (OperationCanceledException)
        {
            // Encerrando.
        }
    }

    private sealed class Conexao(NamedPipeServerStream pipe, string sid)
    {
        private readonly SemaphoreSlim _escrita = new(1, 1);

        public string Sid { get; } = sid;

        public async Task EnviarAsync(JsonObject mensagem, CancellationToken cancelar)
        {
            byte[] linha = Encoding.UTF8.GetBytes(mensagem.ToJsonString() + "\n");
            await _escrita.WaitAsync(cancelar);
            try
            {
                await pipe.WriteAsync(linha, cancelar);
                await pipe.FlushAsync(cancelar);
            }
            finally
            {
                _escrita.Release();
            }
        }

        public void Fechar()
        {
            try
            {
                pipe.Dispose();
            }
            catch (IOException)
            {
                // Já fechado.
            }
        }
    }

    private sealed class Rodada(string id, Conexao conexao, Action<LinhaDeSaida> aoSair, ServidorDaJanela servidor) : IProcessoLancado
    {
        private readonly TaskCompletionSource<Termino> _terminou = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public TaskCompletionSource Lancou { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);

        public Conexao Conexao { get; } = conexao;

        public int Pid { get; set; }

        public Task<Termino> Terminou => _terminou.Task;

        public void AoSair(LinhaDeSaida linha) => aoSair(linha);

        public void Terminar(Termino termino)
        {
            Lancou.TrySetException(new FalhaAoLancar("JANELA_FECHADA", "a janela fechou antes de lançar a pasta local"));
            if (_terminou.TrySetResult(termino))
            {
                servidor.Esquecer(id);
            }
        }

        public async Task PararAsync()
        {
            try
            {
                await Conexao.EnviarAsync(new JsonObject { ["tipo"] = "parar", ["id"] = id }, CancellationToken.None);
            }
            catch (Exception ex) when (ex is IOException or ObjectDisposedException)
            {
                Terminar(new Termino(null, MotivoDoTermino.HostCaiu));
                return;
            }

            if (await Task.WhenAny(_terminou.Task, Task.Delay(EsperaDoParar)) != _terminou.Task)
            {
                Terminar(new Termino(null, MotivoDoTermino.Parado));
            }
        }
    }
}
