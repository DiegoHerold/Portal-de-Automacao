namespace Biason.Agent.Core;

/// <summary>
/// Códigos de erro do Agent que não têm casa mais específica (Agent 0.5.0). Todo código que o Agent manda ao Portal, na
/// implantação, na tentativa ou na recusa, está em <c>contracts/errors/v1/catalogo.json</c>, com a etapa, quem resolve e
/// o que fazer (<c>backend/tests/contracts/test_catalogo_de_erros.py</c> varre o código do Agent e confere).
/// </summary>
public static class CodigosDeErro
{
    /// <summary>A entrada do manifesto assinado não diz como rodar, tem tipo desconhecido ou aponta para fora do pacote.</summary>
    public const string EntradaInvalida = "ENTRY_INVALID";

    /// <summary>A chave ou a versão da automação está fora do formato do contrato (nunca vira nome de pasta).</summary>
    public const string ChaveInvalida = "AUTOMATION_KEY_INVALID";

    /// <summary>O <c>.portal/automacao.json</c> do pacote assinado está grande demais, ilegível ou não é um objeto.</summary>
    public const string DescricaoInvalida = "VERSION_DESCRIPTION_INVALID";
}
