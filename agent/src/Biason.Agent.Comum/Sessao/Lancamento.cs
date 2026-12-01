using System.Security.Principal;

namespace Biason.Agent.Comum.Sessao;

/// <summary>Como o núcleo sobe o servidor do pipe da sessão.</summary>
public sealed record OpcoesDoServidorDaSessao
{
    /// <summary>O nome do pipe (sem <c>\\.\pipe\</c>). Nos testes, um nome único por teste.</summary>
    public string NomeDoPipe { get; init; } = ProtocoloDaSessao.NomeDoPipe;

    /// <summary>As contas que podem ser host de sessão (a conta robô; no assistido, a da pessoa). Leitura e escrita no pipe.</summary>
    public required IReadOnlyList<SecurityIdentifier> ClientesPermitidos { get; init; }

    /// <summary>
    /// O dono do pipe, o único com controle total e o que o host confere. Em produção, o SID do serviço
    /// (<see cref="SidDoServico.PortalBiason"/>), que só o processo do serviço tem (o núcleo herda do vigia); sem isto, o
    /// usuário do processo (nos testes).
    /// </summary>
    public SecurityIdentifier? DonoDoPipe { get; init; }

    public TimeSpan IntervaloDoVivo { get; init; } = ProtocoloDaSessao.IntervaloDoVivo;

    public TimeSpan SilencioMaximo { get; init; } = ProtocoloDaSessao.SilencioMaximo;

    /// <summary>Quanto espera o <c>lancado</c> ou o <c>falhou</c> do host.</summary>
    public TimeSpan EsperaDoLancamento { get; init; } = TimeSpan.FromSeconds(30);

    /// <summary>Quanto espera o <c>ola</c> de quem acabou de conectar.</summary>
    public TimeSpan EsperaDoOla { get; init; } = TimeSpan.FromSeconds(10);
}

/// <summary>O que o núcleo pede para lançar. O host confere tudo de novo (pastas permitidas, limites).</summary>
public sealed record PedidoDeLancamento
{
    /// <summary>Único entre os lançamentos ativos (por exemplo, o id da tentativa). Letras, números, <c>-</c>, <c>_</c> e <c>.</c>.</summary>
    public required string Id { get; init; }

    public required string Executavel { get; init; }

    public IReadOnlyList<string> Argumentos { get; init; } = [];

    public required string PastaDeTrabalho { get; init; }

    /// <summary>Os valores nunca vão para log (nem do núcleo, nem do host).</summary>
    public IReadOnlyDictionary<string, string> Ambiente { get; init; } = new Dictionary<string, string>();

    public required LimitesDoLancamento Limites { get; init; }

    /// <summary>Recebe stdout e stderr pelo <see cref="AoReceberSaida"/>.</summary>
    public bool CapturarSaida { get; init; }

    /// <summary>Automação de tela: o processo pode ter janela.</summary>
    public bool Janela { get; init; }

    /// <summary>A sessão do Windows em que roda; sem isto, o único host conectado.</summary>
    public int? SessaoWindows { get; init; }

    /// <summary>
    /// Cada linha de saída, na ordem em que chega. Fica ligado antes de o pedido sair, então nenhuma linha se perde.
    /// Roda na leitura do pipe: deve ser rápido e não lançar.
    /// </summary>
    public Action<LinhaDeSaida>? AoReceberSaida { get; init; }

    internal MensagemLancar ParaMensagem()
    {
        return new MensagemLancar
        {
            Id = Id,
            Executavel = Executavel,
            Argumentos = Argumentos,
            PastaDeTrabalho = PastaDeTrabalho,
            Ambiente = Ambiente,
            Limites = Limites,
            CapturarSaida = CapturarSaida,
            Janela = Janela,
        };
    }
}

public sealed record LinhaDeSaida(FluxoDeSaida Fluxo, string Linha);

/// <summary>Como acabou. <see cref="CodigoDeSaida"/> é o do processo principal (nulo se o host caiu).</summary>
public sealed record Termino(int? CodigoDeSaida, MotivoDoTermino Motivo);

/// <summary>Um host de sessão conectado e conferido.</summary>
public sealed record HostConectado(int SessaoWindows, string UsuarioSid, int Pid, bool Interativa, DateTimeOffset ConectadoEm);

/// <summary>Não lançou. <see cref="Codigo"/> é um de <see cref="CodigosDeFalha"/>.</summary>
public sealed class FalhaAoLancarException : Exception
{
    public FalhaAoLancarException()
        : this(CodigosDeFalha.FalhaAoCriar, "")
    {
    }

    public FalhaAoLancarException(string mensagem)
        : this(CodigosDeFalha.FalhaAoCriar, mensagem)
    {
    }

    public FalhaAoLancarException(string mensagem, Exception interna)
        : base(mensagem, interna)
    {
        Codigo = CodigosDeFalha.FalhaAoCriar;
        Detalhe = mensagem;
    }

    public FalhaAoLancarException(string codigo, string detalhe)
        : base($"{codigo}: {detalhe}")
    {
        Codigo = codigo;
        Detalhe = detalhe;
    }

    public string Codigo { get; }

    public string Detalhe { get; }
}

/// <summary>Um processo lançado pelo host de sessão, do ponto de vista do núcleo.</summary>
public sealed class Lancamento
{
    private readonly TaskCompletionSource<Termino> _termino = new(TaskCreationOptions.RunContinuationsAsynchronously);
    private readonly Action<LinhaDeSaida>? _aoReceberSaida;

    internal Lancamento(string id, int sessaoWindows, Action<LinhaDeSaida>? aoReceberSaida)
    {
        Id = id;
        SessaoWindows = sessaoWindows;
        _aoReceberSaida = aoReceberSaida;
    }

    public string Id { get; }

    public int SessaoWindows { get; }

    /// <summary>O PID do processo principal (0 até o host responder).</summary>
    public int Pid { get; internal set; }

    public bool Terminou => _termino.Task.IsCompleted;

    /// <summary>Completa quando o job inteiro acabou, ou com <see cref="MotivoDoTermino.HostCaiu"/> se o host caiu.</summary>
    public Task<Termino> TerminouAsync(CancellationToken cancelar = default) => _termino.Task.WaitAsync(cancelar);

    internal void ReceberSaida(LinhaDeSaida linha)
    {
        if (_termino.Task.IsCompleted)
        {
            return;
        }

        try
        {
            _aoReceberSaida?.Invoke(linha);
        }
#pragma warning disable CA1031 // Quem recebe a saída não derruba a conexão com o host.
        catch (Exception)
#pragma warning restore CA1031
        {
        }
    }

    internal bool Terminar(Termino termino) => _termino.TrySetResult(termino);
}
