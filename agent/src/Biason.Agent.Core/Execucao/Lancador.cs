namespace Biason.Agent.Core.Execucao;

/// <summary>
/// O que o núcleo pede para lançar uma automação (plano, seção 7.4). Quem lança é o host de sessão, na conta que executa
/// (o robô na máquina dedicada): o núcleo roda como serviço e não abre processo na sessão de ninguém.
/// </summary>
/// <param name="Id">A tentativa (<c>execution_attempt_id</c>).</param>
/// <param name="Executavel">Caminho absoluto, sempre dentro das pastas conferidas do Agent (ou o PowerShell do Windows).</param>
/// <param name="Janela">Automação de tela: o processo tem janela; nas outras, não.</param>
/// <param name="PastaLocal">Pasta local (Fase 5b): a automação local; quem lança é a janela, com o que a pessoa confirmou.</param>
/// <param name="PastaAssinada">Pasta assinada (Fase 5c): <c>{arquivos, entrada}</c> do manifesto conferido; a janela confere
/// cada arquivo da pasta e roda a entrada assinada, sem pedir confirmação.</param>
public sealed record PedidoDeLancamento(
    string Id,
    string Executavel,
    IReadOnlyList<string> Argumentos,
    string PastaDeTrabalho,
    IReadOnlyDictionary<string, string> Ambiente,
    int MemoriaMb,
    int Processos,
    int TempoMaximoSegundos,
    bool CapturarSaida,
    bool Janela,
    string? PastaLocal = null,
    System.Text.Json.Nodes.JsonObject? PastaAssinada = null);

public enum MotivoDoTermino
{
    Normal,
    Parado,
    Tempo,
    Memoria,
    Processos,
    HostCaiu,
}

public sealed record Termino(int? CodigoDeSaida, MotivoDoTermino Motivo);

/// <summary>Uma linha da saída padrão (ou de erro, <paramref name="Erro"/>) da automação.</summary>
public sealed record LinhaDeSaida(bool Erro, string Texto);

/// <summary>A conta do Windows que executa as automações nesta máquina, contada pelo host de sessão conectado.</summary>
/// <param name="Sid">O SID da conta: o pipe da execução só aceita esta conta.</param>
/// <param name="Interativa">O host está numa sessão com tela (pode rodar automação de tela).</param>
public sealed record ContaDeExecucao(string Sid, bool Interativa);

/// <summary>Um processo lançado (e o Job Object dele, que fica com o host).</summary>
public interface IProcessoLancado
{
    int Pid { get; }

    /// <summary>Completa quando a árvore inteira terminou (ou o host caiu).</summary>
    Task<Termino> Terminou { get; }

    /// <summary>Encerra a árvore inteira (o Job Object).</summary>
    Task PararAsync();
}

public sealed class FalhaAoLancar(string codigo, string detalhe) : Exception($"{codigo}: {detalhe}")
{
    public string Codigo { get; } = codigo;
}

/// <summary>Quem lança as automações: o host de sessão, pelo pipe <c>PortalBiason.Sessao</c>.</summary>
public interface ILancador
{
    /// <summary><c>null</c> enquanto nenhum host de sessão está conectado: sem ele, o Agent não aceita oferta.</summary>
    ContaDeExecucao? Conta { get; }

    /// <summary>Lança suspenso, põe no Job Object e só então solta. <paramref name="aoSair"/> recebe a saída desde a primeira linha.</summary>
    Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento);
}
