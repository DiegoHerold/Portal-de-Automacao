using System.Security.Principal;
using Biason.Agent.Comum;
using Sessao = Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// O <see cref="ILancador"/> de verdade: o pipe <c>PortalBiason.Sessao</c>, onde o host de sessão de cada conta que
/// executa se apresenta (Fase 5). Só as contas configuradas conectam; o dono do pipe é o SID do serviço
/// <c>NT SERVICE\PortalBiason</c> quando o núcleo roda pelo serviço (o host recusa outro dono).
/// </summary>
public sealed class LancadorPeloHost : ILancador, IAsyncDisposable
{
    private readonly Sessao.ServidorDaSessao _servidor;

    public LancadorPeloHost(Configuracao config, Registro registro)
    {
        ArgumentNullException.ThrowIfNull(config);
        _servidor = new Sessao.ServidorDaSessao(
            new Sessao.OpcoesDoServidorDaSessao
            {
                NomeDoPipe = config.PipeDaSessao,
                ClientesPermitidos = config.ContasQueExecutam.Select(sid => new SecurityIdentifier(sid)).ToList(),
                DonoDoPipe = DonoDosPipes(),
            },
            registro);
    }

    /// <summary>
    /// O SID do serviço, se este processo o tem (subiu pelo serviço); senão, <c>null</c> (o usuário do processo, nos
    /// testes). Assim nenhum outro serviço LocalService fica dono dos pipes do Agent.
    /// </summary>
    public static SecurityIdentifier? DonoDosPipes()
    {
        using WindowsIdentity eu = WindowsIdentity.GetCurrent();
        SecurityIdentifier servico = Sessao.SidDoServico.PortalBiason;
        return eu.Groups?.Any(grupo => grupo.Equals(servico)) == true ? servico : null;
    }

    public ContaDeExecucao? Conta =>
        _servidor.HostsConectados.FirstOrDefault() is { } host ? new ContaDeExecucao(host.UsuarioSid, host.Interativa) : null;

    public Task IniciarAsync(CancellationToken cancelamento) => _servidor.IniciarAsync(cancelamento);

    public async Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pedido);
        var paraOHost = new Sessao.PedidoDeLancamento
        {
            Id = pedido.Id,
            Executavel = pedido.Executavel,
            Argumentos = pedido.Argumentos,
            PastaDeTrabalho = pedido.PastaDeTrabalho,
            Ambiente = pedido.Ambiente,
            Limites = new Sessao.LimitesDoLancamento
            {
                MemoriaMb = pedido.MemoriaMb,
                Processos = pedido.Processos,
                TempoMaximoS = pedido.TempoMaximoSegundos,
            },
            CapturarSaida = pedido.CapturarSaida,
            Janela = pedido.Janela,
            AoReceberSaida = pedido.CapturarSaida ? linha => aoSair(new LinhaDeSaida(linha.Fluxo == Sessao.FluxoDeSaida.Stderr, linha.Linha)) : null,
        };
        try
        {
            Sessao.Lancamento lancamento = await _servidor.LancarAsync(paraOHost, cancelamento);
            return new Processo(_servidor, lancamento);
        }
        catch (Sessao.FalhaAoLancarException ex)
        {
            throw new FalhaAoLancar(ex.Codigo, ex.Detalhe);
        }
    }

    public ValueTask DisposeAsync() => _servidor.DisposeAsync();

    private sealed class Processo(Sessao.ServidorDaSessao servidor, Sessao.Lancamento lancamento) : IProcessoLancado
    {
        public int Pid => lancamento.Pid;

        public Task<Termino> Terminou { get; } = Converter(lancamento);

        public Task PararAsync() => servidor.PararAsync(lancamento.Id);

        private static async Task<Termino> Converter(Sessao.Lancamento lancamento)
        {
            Sessao.Termino termino = await lancamento.TerminouAsync();
            MotivoDoTermino motivo = termino.Motivo switch
            {
                Sessao.MotivoDoTermino.Normal => MotivoDoTermino.Normal,
                Sessao.MotivoDoTermino.Parado => MotivoDoTermino.Parado,
                Sessao.MotivoDoTermino.Tempo => MotivoDoTermino.Tempo,
                Sessao.MotivoDoTermino.Memoria => MotivoDoTermino.Memoria,
                Sessao.MotivoDoTermino.Processos => MotivoDoTermino.Processos,
                _ => MotivoDoTermino.HostCaiu,
            };
            return new Termino(termino.CodigoDeSaida, motivo);
        }
    }
}
