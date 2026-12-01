using System.Text.RegularExpressions;

namespace Biason.Agent.Confianca;

/// <summary>
/// Os <c>pattern</c> dos schemas de <c>contracts/release/v1</c>. Âncoras <c>\A</c> e <c>\z</c>: no .NET (e no
/// Python), <c>$</c> também casa antes de um <c>\n</c> final, e no JSON Schema não.
/// </summary>
internal static partial class Padroes
{
    [GeneratedRegex(@"\A[0-9a-f]{64}\z")]
    public static partial Regex Sha256();

    [GeneratedRegex(@"\A[0-9a-f]{16}\z")]
    public static partial Regex KeyId();

    [GeneratedRegex(@"\A[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]Z\z")]
    public static partial Regex DataHora();

    [GeneratedRegex(
        @"\A(?<maior>0|[1-9][0-9]*)\.(?<menor>0|[1-9][0-9]*)\.(?<correcao>0|[1-9][0-9]*)" +
        @"(?:-(?<pre>(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*))?" +
        @"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?\z")]
    public static partial Regex SemVer();

    [GeneratedRegex(@"\A-----BEGIN PUBLIC KEY-----\n[A-Za-z0-9+/=\n]{1,300}-----END PUBLIC KEY-----\n?\z")]
    public static partial Regex ChavePublicaPem();

    [GeneratedRegex(@"\A[A-Za-z0-9_-]{1,128}\z")]
    public static partial Regex TextoDaAssinatura();

    [GeneratedRegex(@"\A[a-z][a-z0-9]*([._-][a-z0-9]+)*\z")]
    public static partial Regex ChaveDoManifesto();

    [GeneratedRegex(@"\A([0-9a-f]{40}|[0-9a-f]{64})\z")]
    public static partial Regex Commit();

    [GeneratedRegex(@"\A[A-Za-z0-9_.+-]+\.whl\z")]
    public static partial Regex NomeDaWheel();

    [GeneratedRegex(@"\A[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*\z")]
    public static partial Regex ModuloPython();

    [GeneratedRegex(@"\A[A-Za-z_][A-Za-z0-9_]*\z")]
    public static partial Regex FuncaoPython();
}
