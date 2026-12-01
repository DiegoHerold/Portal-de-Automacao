namespace Biason.Agent.Confianca;

/// <summary>Limites de <c>contracts/release/v1</c> (README, seção "Formato").</summary>
public static class Limites
{
    public const int BytesDoEnvelope = 1_048_576;

    public const int BytesDaDeclaracao = 65_536;

    /// <summary>2^53 - 1: o maior inteiro que o JSON do contrato aceita (em módulo).</summary>
    public const long MaiorInteiro = 9_007_199_254_740_991;

    public const int Assinaturas = 4;

    public const int ChavesDeclaradas = 8;

    public const int Arquivos = 5_000;

    public const int Wheels = 2_000;

    /// <summary>Argumentos da entrada de uma automação (cada um até 512 caracteres).</summary>
    public const int Argumentos = 32;

    public static readonly TimeSpan ValidadeMaximaDaDeclaracao = TimeSpan.FromDays(366);
}
