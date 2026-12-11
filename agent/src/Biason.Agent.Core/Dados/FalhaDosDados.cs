namespace Biason.Agent.Core.Dados;

/// <summary>
/// Os códigos dos dados das automações (<c>contracts/dados/v1</c>, Agent 0.5.0): os do <c>agent.dados.andamento</c> e as
/// duas recusas de oferta (<c>contracts/errors/rejection-codes.json</c>).
/// </summary>
public static class CodigosDosDados
{
    public const string RotinaAusente = "DADOS_ROTINA_AUSENTE";
    public const string RotinaFalhou = "DADOS_ROTINA_FALHOU";
    public const string VersaoNaoInstalada = "DADOS_VERSAO_NAO_INSTALADA";
    public const string SemHost = "DADOS_SEM_HOST";
    public const string JaExistem = "DADOS_JA_EXISTEM";
    public const string SemDados = "DADOS_SEM_DADOS";
    public const string IdentidadeDiferente = "DADOS_IDENTIDADE_DIFERENTE";
    public const string EstruturaIncompativel = "DADOS_ESTRUTURA_INCOMPATIVEL";
    public const string MigracaoPendente = "DADOS_MIGRACAO_PENDENTE";
    public const string Bloqueados = "DADOS_BLOQUEADOS";
    public const string ExecucaoEmAndamento = "DADOS_EXECUCAO_EM_ANDAMENTO";
    public const string SemEspaco = "DADOS_SEM_ESPACO";
    public const string Integridade = "DADOS_INTEGRIDADE";
    public const string TransferenciaFalhou = "DADOS_TRANSFERENCIA_FALHOU";
    public const string TransferenciaVencida = "DADOS_TRANSFERENCIA_VENCIDA";
    public const string OrigemInacessivel = "DADOS_ORIGEM_INACESSIVEL";
    public const string PedidoInvalido = "DADOS_PEDIDO_INVALIDO";

    /// <summary>Recusa de oferta: os dados da automação estão bloqueados nesta máquina.</summary>
    public const string OfertaBloqueada = "DADOS_BLOQUEADOS";

    /// <summary>Recusa de oferta: a máquina não tem os dados certos ou depende da principal, que não está disponível.</summary>
    public const string OfertaIndisponivel = "DADOS_INDISPONIVEIS";
}

/// <summary>Um passo dos dados que não deu certo: o código do contrato e o motivo para pessoas (sem valor nem conteúdo).</summary>
/// <param name="Recusado"><c>true</c>: o passo nem começou (estado <c>recusado</c>); senão, <c>falhou</c>.</param>
public sealed class FalhaDosDados(string codigo, string detalhe, bool recusado = false) : Exception($"{codigo}: {detalhe}")
{
    public string Codigo { get; } = codigo;

    public string Detalhe { get; } = detalhe;

    public bool Recusado { get; } = recusado;

    /// <summary>O que já se sabe (a identidade lida, a proteção feita antes...): vai no <c>resultado</c> do andamento final.</summary>
    public System.Text.Json.Nodes.JsonObject? Resultado { get; init; }
}
