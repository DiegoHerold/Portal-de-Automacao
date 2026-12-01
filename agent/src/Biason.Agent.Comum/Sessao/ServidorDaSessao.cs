using System.Collections.Concurrent;
using System.IO.Pipes;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text.RegularExpressions;

namespace Biason.Agent.Comum.Sessao;

/// <summary>
/// O lado do núcleo do pipe da sessão (plano, seções 4 e 7.4). O núcleo roda no serviço e não consegue abrir processo
/// na sessão de quem executa; o host de sessão, que roda nessa sessão, conecta aqui e lança por ele.
/// </summary>
/// <remarks>
/// <para>O pipe é criado com primeira instância exclusiva, recusa clientes remotos e tem ACL explícita
/// (<see cref="SegurancaDoPipe"/>). Sempre fica uma instância esperando, para o nome nunca ficar livre.</para>
/// <para>Quem conecta é conferido pelo token (o SID tem de estar em <see cref="OpcoesDoServidorDaSessao.ClientesPermitidos"/>
/// e o <c>ola</c> tem de bater com o SID e a sessão do token). Um host por sessão do Windows: um novo da mesma sessão
/// substitui o antigo, e o que estava rodando pelo antigo termina com <see cref="MotivoDoTermino.HostCaiu"/>.</para>
/// </remarks>
public sealed partial class ServidorDaSessao : IAsyncDisposable
{
    private const int MaximoDeInstancias = 32;

    private readonly OpcoesDoServidorDaSessao _opcoes;
    private readonly Registro? _registro;
    private readonly HashSet<SecurityIdentifier> _permitidos;
    private readonly PipeSecurity _seguranca;
    private readonly ConcurrentDictionary<int, ConexaoDoHost> _hosts = new();
    private readonly ConcurrentDictionary<string, (ConexaoDoHost Host, Lancamento Lancamento)> _lancamentos = new(StringComparer.Ordinal);
    private readonly CancellationTokenSource _parar = new();
    private readonly Lock _trava = new();
    private NamedPipeServerStream? _esperando;
    private Task? _aceitar;
    private event Action? HostsMudaram;

    public ServidorDaSessao(OpcoesDoServidorDaSessao opcoes, Registro? registro = null)
    {
        ArgumentNullException.ThrowIfNull(opcoes);
        if (opcoes.ClientesPermitidos.Count == 0)
        {
            throw new ArgumentException("nenhuma conta permitida para o host de sessão", nameof(opcoes));
        }

        _opcoes = opcoes;
        _registro = registro;
        _permitidos = [.. opcoes.ClientesPermitidos];
        using WindowsIdentity atual = WindowsIdentity.GetCurrent();
        SecurityIdentifier servidor = atual.User ?? throw new InvalidOperationException("processo sem usuário");
        _seguranca = SegurancaDoPipe.Montar(opcoes.DonoDoPipe ?? servidor, opcoes.ClientesPermitidos);
    }

    /// <summary>Os hosts conectados agora, um por sessão do Windows.</summary>
    public IReadOnlyList<HostConectado> HostsConectados => [.. _hosts.Values.Select(h => h.Descricao).OrderBy(h => h.SessaoWindows)];

    /// <summary>
    /// Cria o pipe (se o nome já existir, lança <see cref="IOException"/>: alguém chegou antes) e começa a aceitar hosts.
    /// </summary>
    public Task IniciarAsync(CancellationToken cancelar = default)
    {
        cancelar.ThrowIfCancellationRequested();
        lock (_trava)
        {
            if (_aceitar is not null)
            {
                throw new InvalidOperationException("o servidor da sessão já começou");
            }

            _esperando = SegurancaDoPipe.CriarInstancia(_opcoes.NomeDoPipe, _seguranca, primeira: true, MaximoDeInstancias);
            _aceitar = Task.Run(() => AceitarAsync(_parar.Token), CancellationToken.None);
        }

        _registro?.Info("sessao.servidor_iniciou", "pipe da sessão criado", new { pipe = _opcoes.NomeDoPipe });
        return Task.CompletedTask;
    }

    /// <summary>Espera até haver um host conectado (na sessão pedida, ou qualquer um).</summary>
    public async Task<HostConectado> EsperarHostAsync(int? sessaoWindows, CancellationToken cancelar)
    {
        var mudou = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void Avisar() => mudou.TrySetResult();
        while (true)
        {
            mudou = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            HostsMudaram += Avisar;
            try
            {
                ConexaoDoHost? host = Escolher(sessaoWindows);
                if (host is not null)
                {
                    return host.Descricao;
                }

                await mudou.Task.WaitAsync(cancelar).ConfigureAwait(false);
            }
            finally
            {
                HostsMudaram -= Avisar;
            }
        }
    }

    /// <summary>
    /// Pede ao host para lançar e espera o <c>lancado</c>. Se o host recusar, ou não houver host, lança
    /// <see cref="FalhaAoLancarException"/> com o código.
    /// </summary>
    public async Task<Lancamento> LancarAsync(PedidoDeLancamento pedido, CancellationToken cancelar)
    {
        ArgumentNullException.ThrowIfNull(pedido);
        if (!IdValido().IsMatch(pedido.Id))
        {
            throw new FalhaAoLancarException(CodigosDeFalha.PedidoInvalido, "id inválido");
        }

        ConexaoDoHost host = Escolher(pedido.SessaoWindows)
            ?? throw new FalhaAoLancarException(CodigosDeFalha.SemHostDeSessao, pedido.SessaoWindows is int s
                ? $"nenhum host de sessão na sessão {s}"
                : "nenhum host de sessão conectado");

        var lancamento = new Lancamento(pedido.Id, host.Descricao.SessaoWindows, pedido.AoReceberSaida);
        if (!_lancamentos.TryAdd(pedido.Id, (host, lancamento)))
        {
            throw new FalhaAoLancarException(CodigosDeFalha.PedidoInvalido, "já existe um lançamento com esse id");
        }

        try
        {
            int pid = await host.LancarAsync(pedido.ParaMensagem(), lancamento, _opcoes.EsperaDoLancamento, cancelar).ConfigureAwait(false);
            lancamento.Pid = pid;
            _registro?.Info("sessao.lancado", "processo lançado na sessão", new { id = pedido.Id, pid, sessao = lancamento.SessaoWindows });
            return lancamento;
        }
        catch (Exception ex)
        {
            _lancamentos.TryRemove(new KeyValuePair<string, (ConexaoDoHost, Lancamento)>(pedido.Id, (host, lancamento)));
            if (ex is FalhaAoLancarException falha)
            {
                _registro?.Aviso("sessao.nao_lancou", "o host de sessão não lançou", new { id = pedido.Id, codigo = falha.Codigo, detalhe = falha.Detalhe });
            }

            throw;
        }
    }

    /// <summary>Pede ao host para encerrar o job inteiro. <c>false</c> se não há lançamento ativo com esse id.</summary>
    public async Task<bool> PararAsync(string id, CancellationToken cancelar = default)
    {
        if (!_lancamentos.TryGetValue(id, out (ConexaoDoHost Host, Lancamento Lancamento) ativo))
        {
            return false;
        }

        _registro?.Info("sessao.parar", "pedido para parar", new { id });
        return await ativo.Host.PararAsync(id, cancelar).ConfigureAwait(false);
    }

    private ConexaoDoHost? Escolher(int? sessaoWindows)
    {
        if (sessaoWindows is int sessao)
        {
            return _hosts.TryGetValue(sessao, out ConexaoDoHost? naSessao) && naSessao.Aceito ? naSessao : null;
        }

        List<ConexaoDoHost> aceitos = [.. _hosts.Values.Where(h => h.Aceito)];
        return aceitos.Count == 1 ? aceitos[0] : null;
    }

    private async Task AceitarAsync(CancellationToken parar)
    {
        while (!parar.IsCancellationRequested)
        {
            NamedPipeServerStream? esperando;
            lock (_trava)
            {
                esperando = _esperando;
            }

            if (esperando is null)
            {
                return;
            }

            try
            {
                await esperando.WaitForConnectionAsync(parar).ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch (IOException ex)
            {
                // O cliente desistiu entre conectar e ser aceito: troca a instância.
                _registro?.Aviso("sessao.conexao_falhou", "conexão ao pipe da sessão falhou", new { erro = ex.Message });
                await TrocarInstanciaAsync(esperando, parar).ConfigureAwait(false);
                continue;
            }

            // Uma nova instância fica esperando antes de atender esta: o nome nunca fica livre.
            NamedPipeServerStream conectado = esperando;
            await TrocarInstanciaAsync(null, parar).ConfigureAwait(false);
            _ = Task.Run(() => AtenderAsync(conectado, parar), CancellationToken.None);
        }
    }

    private async Task TrocarInstanciaAsync(NamedPipeServerStream? descartar, CancellationToken parar)
    {
        if (descartar is not null)
        {
            await descartar.DisposeAsync().ConfigureAwait(false);
        }

        while (!parar.IsCancellationRequested)
        {
            try
            {
                NamedPipeServerStream nova = SegurancaDoPipe.CriarInstancia(_opcoes.NomeDoPipe, _seguranca, primeira: false, MaximoDeInstancias);
                lock (_trava)
                {
                    if (parar.IsCancellationRequested)
                    {
                        nova.Dispose();
                        _esperando = null;
                        return;
                    }

                    _esperando = nova;
                }

                return;
            }
            catch (IOException ex)
            {
                // Todas as instâncias ocupadas: espera alguma fechar.
                _registro?.Aviso("sessao.instancia_falhou", "não deu para criar outra instância do pipe", new { erro = ex.Message });
                try
                {
                    await Task.Delay(TimeSpan.FromSeconds(1), parar).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    return;
                }
            }
        }
    }

    private async Task AtenderAsync(NamedPipeServerStream pipe, CancellationToken parar)
    {
        var canal = new CanalDeLinhas(pipe);
        ConexaoDoHost? conexao = null;
        try
        {
            conexao = await ApresentarAsync(pipe, canal, parar).ConfigureAwait(false);
            if (conexao is null)
            {
                return;
            }

            if (_hosts.TryGetValue(conexao.Descricao.SessaoWindows, out ConexaoDoHost? antigo))
            {
                _registro?.Aviso("sessao.host_substituido", "outro host conectou na mesma sessão; o antigo sai", new { sessao = conexao.Descricao.SessaoWindows });
                antigo.Encerrar();
            }

            _hosts[conexao.Descricao.SessaoWindows] = conexao;
            conexao.Aceito = true;
            HostsMudaram?.Invoke();
            _registro?.Info("sessao.host_conectou", "host de sessão conectado", new
            {
                sessao = conexao.Descricao.SessaoWindows,
                usuario = conexao.Descricao.UsuarioSid,
                pid = conexao.Descricao.Pid,
                interativa = conexao.Descricao.Interativa,
            });

            await conexao.RodarAsync(parar).ConfigureAwait(false);
        }
#pragma warning disable CA1031 // Nada do que um cliente faça derruba o servidor: a conexão dele cai, e só.
        catch (Exception ex)
#pragma warning restore CA1031
        {
            _registro?.Aviso("sessao.conexao_caiu", "conexão com o host de sessão caiu", new { erro = ex.GetType().Name, detalhe = ex.Message });
        }
        finally
        {
            if (conexao is not null)
            {
                conexao.Encerrar();
                if (_hosts.TryRemove(new KeyValuePair<int, ConexaoDoHost>(conexao.Descricao.SessaoWindows, conexao)))
                {
                    _registro?.Info("sessao.host_saiu", "host de sessão desconectou", new { sessao = conexao.Descricao.SessaoWindows });
                }

                foreach ((string id, (ConexaoDoHost Host, Lancamento Lancamento) ativo) in _lancamentos)
                {
                    if (ReferenceEquals(ativo.Host, conexao))
                    {
                        _lancamentos.TryRemove(id, out _);
                        if (ativo.Lancamento.Terminar(new Termino(null, MotivoDoTermino.HostCaiu)))
                        {
                            _registro?.Aviso("sessao.host_caiu", "o host caiu com o processo rodando", new { id });
                        }
                    }
                }

                HostsMudaram?.Invoke();
            }

            await canal.DisposeAsync().ConfigureAwait(false);
        }
    }

    /// <summary>Lê o <c>ola</c>, confere o cliente pelo token e responde. <c>null</c> se recusou.</summary>
    private async Task<ConexaoDoHost?> ApresentarAsync(NamedPipeServerStream pipe, CanalDeLinhas canal, CancellationToken parar)
    {
        using var espera = CancellationTokenSource.CreateLinkedTokenSource(parar);
        espera.CancelAfter(_opcoes.EsperaDoOla);
        MensagemDaSessao? primeira = await canal.LerAsync(espera.Token).ConfigureAwait(false);
        if (primeira is not MensagemOla ola)
        {
            _registro?.Aviso("sessao.cliente_recusado", "a primeira mensagem não foi ola", new { tipo = primeira?.Tipo });
            return null;
        }

        // Só depois de ler dá para pegar o token do cliente (ERROR_CANNOT_IMPERSONATE antes disso).
        int pid = SegurancaDoPipe.PidDoCliente(pipe);
        (SecurityIdentifier usuario, int sessao) = SegurancaDoPipe.IdentificarCliente(pipe);
        if (!_permitidos.Contains(usuario))
        {
            // Fecha sem explicar: quem não é permitido não recebe nada.
            _registro?.Aviso("sessao.cliente_recusado", "conta não permitida no pipe da sessão", new { usuario = usuario.Value, pid, sessao });
            return null;
        }

        string? motivo = null;
        if (ola.Versao != ProtocoloDaSessao.Versao)
        {
            motivo = "versao_incompativel";
        }
        else if (!string.Equals(ola.UsuarioSid, usuario.Value, StringComparison.OrdinalIgnoreCase))
        {
            motivo = "usuario_nao_confere";
        }
        else if (ola.SessaoWindows != sessao)
        {
            motivo = "sessao_nao_confere";
        }

        if (motivo is not null)
        {
            _registro?.Aviso("sessao.cliente_recusado", "o ola não confere com o token", new { motivo, usuario = usuario.Value, pid, sessao });
            await canal.EnviarAsync(new MensagemErro { Motivo = motivo }, parar).ConfigureAwait(false);
            return null;
        }

        var descricao = new HostConectado(sessao, usuario.Value, pid, ola.Interativa, DateTimeOffset.UtcNow);
        await canal.EnviarAsync(new MensagemOk(), parar).ConfigureAwait(false);
        return new ConexaoDoHost(descricao, canal, _opcoes, this);
    }

    private void TerminouNoHost(ConexaoDoHost host, MensagemTerminou terminou)
    {
        if (_lancamentos.TryGetValue(terminou.Id, out (ConexaoDoHost Host, Lancamento Lancamento) ativo) && ReferenceEquals(ativo.Host, host))
        {
            _lancamentos.TryRemove(terminou.Id, out _);
            ativo.Lancamento.Terminar(new Termino(terminou.CodigoDeSaida, terminou.Motivo));
            _registro?.Info("sessao.terminou", "processo da sessão terminou", new { id = terminou.Id, codigo = terminou.CodigoDeSaida, motivo = terminou.Motivo.ToString() });
        }
    }

    public async ValueTask DisposeAsync()
    {
        await _parar.CancelAsync().ConfigureAwait(false);
        NamedPipeServerStream? esperando;
        lock (_trava)
        {
            esperando = _esperando;
            _esperando = null;
        }

        if (esperando is not null)
        {
            await esperando.DisposeAsync().ConfigureAwait(false);
        }

        foreach (ConexaoDoHost host in _hosts.Values)
        {
            host.Encerrar();
        }

        if (_aceitar is not null)
        {
            try
            {
                await _aceitar.ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
            }
        }

        _parar.Dispose();
    }

    [GeneratedRegex("^[A-Za-z0-9_.-]{1,128}$")]
    private static partial Regex IdValido();

    /// <summary>Uma conexão aceita com um host de sessão.</summary>
    private sealed class ConexaoDoHost
    {
        private readonly CanalDeLinhas _canal;
        private readonly OpcoesDoServidorDaSessao _opcoes;
        private readonly ServidorDaSessao _servidor;
        private readonly CancellationTokenSource _conexao = new();
        private readonly ConcurrentDictionary<string, (Lancamento Lancamento, TaskCompletionSource<int> Resposta)> _pendentes = new(StringComparer.Ordinal);
        private readonly ConcurrentDictionary<string, Lancamento> _ativos = new(StringComparer.Ordinal);

        public ConexaoDoHost(HostConectado descricao, CanalDeLinhas canal, OpcoesDoServidorDaSessao opcoes, ServidorDaSessao servidor)
        {
            Descricao = descricao;
            _canal = canal;
            _opcoes = opcoes;
            _servidor = servidor;
        }

        public HostConectado Descricao { get; }

        public bool Aceito { get; set; }

        public async Task<int> LancarAsync(MensagemLancar lancar, Lancamento lancamento, TimeSpan espera, CancellationToken cancelar)
        {
            var resposta = new TaskCompletionSource<int>(TaskCreationOptions.RunContinuationsAsynchronously);
            _pendentes[lancar.Id] = (lancamento, resposta);
            try
            {
                using var limite = CancellationTokenSource.CreateLinkedTokenSource(cancelar, _conexao.Token);
                try
                {
                    await _canal.EnviarAsync(lancar, limite.Token).ConfigureAwait(false);
                }
                catch (Exception ex) when (ex is IOException or ObjectDisposedException || (ex is OperationCanceledException && !cancelar.IsCancellationRequested))
                {
                    throw new FalhaAoLancarException(CodigosDeFalha.HostCaiu, "o host de sessão caiu antes de receber o pedido");
                }

                try
                {
                    return await resposta.Task.WaitAsync(espera, cancelar).ConfigureAwait(false);
                }
                catch (TimeoutException)
                {
                    // Sem resposta: pede para parar, por garantia, caso tenha lançado.
                    await PararAsync(lancar.Id, CancellationToken.None).ConfigureAwait(false);
                    throw new FalhaAoLancarException(CodigosDeFalha.SemResposta, "o host de sessão não respondeu a tempo");
                }
            }
            finally
            {
                _pendentes.TryRemove(lancar.Id, out _);
            }
        }

        public async Task<bool> PararAsync(string id, CancellationToken cancelar)
        {
            try
            {
                await _canal.EnviarAsync(new MensagemParar { Id = id }, cancelar).ConfigureAwait(false);
                return true;
            }
            catch (Exception ex) when (ex is IOException or ObjectDisposedException)
            {
                return false;
            }
        }

        public async Task RodarAsync(CancellationToken parar)
        {
            using CancellationTokenRegistration ligacao = parar.Register(Encerrar);
            Task vivo = _canal.ManterVivoAsync(_opcoes.IntervaloDoVivo, _opcoes.SilencioMaximo, _conexao);
            try
            {
                while (!_conexao.IsCancellationRequested)
                {
                    MensagemDaSessao? mensagem = await _canal.LerAsync(_conexao.Token).ConfigureAwait(false);
                    if (mensagem is null)
                    {
                        return;
                    }

                    Receber(mensagem);
                }
            }
            catch (OperationCanceledException) when (_conexao.IsCancellationRequested)
            {
            }
            finally
            {
                Encerrar();
                await vivo.ConfigureAwait(false);
                foreach ((Lancamento _, TaskCompletionSource<int> resposta) in _pendentes.Values)
                {
                    resposta.TrySetException(new FalhaAoLancarException(CodigosDeFalha.HostCaiu, "o host de sessão caiu antes de responder"));
                }
            }
        }

        private void Receber(MensagemDaSessao mensagem)
        {
            switch (mensagem)
            {
                case MensagemLancado lancado when _pendentes.TryGetValue(lancado.Id, out (Lancamento Lancamento, TaskCompletionSource<int> Resposta) pendente):
                    _ativos[lancado.Id] = pendente.Lancamento;
                    pendente.Lancamento.Pid = lancado.Pid;
                    pendente.Resposta.TrySetResult(lancado.Pid);
                    break;
                case MensagemFalhou falhou when _pendentes.TryGetValue(falhou.Id, out (Lancamento Lancamento, TaskCompletionSource<int> Resposta) pendente):
                    pendente.Resposta.TrySetException(new FalhaAoLancarException(falhou.Codigo, falhou.Detalhe));
                    break;
                case MensagemSaida saida when _ativos.TryGetValue(saida.Id, out Lancamento? lancamento):
                    lancamento.ReceberSaida(new LinhaDeSaida(saida.Fluxo, saida.Linha));
                    break;
                case MensagemTerminou terminou:
                    _ativos.TryRemove(terminou.Id, out _);
                    _servidor.TerminouNoHost(this, terminou);
                    break;
                default:
                    // vivo (o canal já contou), ou resposta a um pedido que não existe mais.
                    break;
            }
        }

        public void Encerrar()
        {
            try
            {
                _conexao.Cancel();
            }
            catch (ObjectDisposedException)
            {
            }
        }
    }
}
