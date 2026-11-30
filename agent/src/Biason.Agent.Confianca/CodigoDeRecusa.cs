namespace Biason.Agent.Confianca;

/// <summary>
/// Por que a verificação recusou uma declaração, um manifesto ou um pacote.
/// Mesmos códigos e mesma ordem de <c>contracts/release/v1/codigos-de-recusa.json</c>.
/// </summary>
public enum CodigoDeRecusa
{
    ManifestoInvalido,
    RaizInvalida,
    DeclaracaoVencida,
    DeclaracaoAntiga,
    ChaveDesconhecida,
    PapelErrado,
    AssinaturaInvalida,
    AbaixoDoPiso,
    TamanhoDiferente,
    HashDiferente,
}

public static class CodigosDeRecusa
{
    /// <summary>O código como o contrato escreve (<c>MANIFESTO_INVALIDO</c>): é o que vai para log e auditoria.</summary>
    public static string ParaContrato(this CodigoDeRecusa codigo) => codigo switch
    {
        CodigoDeRecusa.ManifestoInvalido => "MANIFESTO_INVALIDO",
        CodigoDeRecusa.RaizInvalida => "RAIZ_INVALIDA",
        CodigoDeRecusa.DeclaracaoVencida => "DECLARACAO_VENCIDA",
        CodigoDeRecusa.DeclaracaoAntiga => "DECLARACAO_ANTIGA",
        CodigoDeRecusa.ChaveDesconhecida => "CHAVE_DESCONHECIDA",
        CodigoDeRecusa.PapelErrado => "PAPEL_ERRADO",
        CodigoDeRecusa.AssinaturaInvalida => "ASSINATURA_INVALIDA",
        CodigoDeRecusa.AbaixoDoPiso => "ABAIXO_DO_PISO",
        CodigoDeRecusa.TamanhoDiferente => "TAMANHO_DIFERENTE",
        CodigoDeRecusa.HashDiferente => "HASH_DIFERENTE",
        _ => throw new ArgumentOutOfRangeException(nameof(codigo), codigo, "código de recusa desconhecido"),
    };
}

/// <summary>
/// A verificação parou. <see cref="Codigo"/> é o código fixo do contrato; <see cref="Detalhe"/> é para log e
/// auditoria (nunca para decidir nada).
/// </summary>
public sealed class PublicacaoRecusada : Exception
{
    public PublicacaoRecusada(CodigoDeRecusa codigo, string detalhe, Exception? causa = null)
        : base($"{codigo.ParaContrato()}: {detalhe}", causa)
    {
        Codigo = codigo;
        Detalhe = detalhe;
    }

    public CodigoDeRecusa Codigo { get; }

    public string Detalhe { get; }
}
