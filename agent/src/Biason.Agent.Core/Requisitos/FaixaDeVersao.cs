namespace Biason.Agent.Core.Requisitos;

/// <summary>
/// A versão instalada e a faixa pedida (<c>contracts/desired-state/v1/README.md</c>, "Versões"), iguais às do Portal e
/// conferidas pelos mesmos casos (<c>deteccao-casos.json</c>):
/// <list type="bullet">
/// <item>a versão vale pelos números do começo, separados por ponto (<c>1.8.0_391</c> → 1, 8, 0; <c>2024 R1</c> → 2024);
/// sem número no começo, é desconhecida;</item>
/// <item>a faixa é como no pip: cláusulas separadas por vírgula, todas precisam valer; <c>&gt;=</c>, <c>&lt;=</c>,
/// <c>&gt;</c>, <c>&lt;</c>, <c>==</c>, <c>!=</c> e <c>~=</c>; a mais curta ganha zeros no fim; <c>==16.*</c> e
/// <c>!=16.*</c> comparam só o começo; <c>~=2.1</c> é <c>&gt;=2.1, ==2.*</c>.</item>
/// </list>
/// Os números são comparados como texto sem zeros à esquerda (pelo tamanho e depois pelos dígitos): nenhum número de
/// versão estoura.
/// </summary>
public static class FaixaDeVersao
{
    private static readonly string[] Operadores = ["~=", "==", "!=", ">=", "<=", ">", "<"];

    /// <summary>Os números do começo da versão. <c>null</c>: versão desconhecida.</summary>
    public static IReadOnlyList<string>? Numeros(string? versao)
    {
        if (versao is null)
        {
            return null;
        }

        string texto = versao.Trim();
        var numeros = new List<string>();
        int i = 0;
        while (true)
        {
            int inicio = i;
            while (i < texto.Length && char.IsAsciiDigit(texto[i]))
            {
                i++;
            }

            if (i == inicio)
            {
                break;
            }

            numeros.Add(SemZerosAEsquerda(texto[inicio..i]));
            if (i + 1 < texto.Length && texto[i] == '.' && char.IsAsciiDigit(texto[i + 1]))
            {
                i++;
                continue;
            }

            break;
        }

        return numeros.Count == 0 ? null : numeros;
    }

    /// <summary>A versão instalada cabe na faixa. Versão desconhecida ou faixa fora do formato: não cabe.</summary>
    public static bool Cabe(string? instalada, string faixa)
    {
        ArgumentNullException.ThrowIfNull(faixa);
        IReadOnlyList<string>? numeros = Numeros(instalada);
        if (numeros is null)
        {
            return false;
        }

        foreach (string pedaco in faixa.Split(','))
        {
            string clausula = pedaco.Trim();
            if (clausula.Length > 0 && !CabeNaClausula(numeros, clausula))
            {
                return false;
            }
        }

        return true;
    }

    /// <summary>Qual de duas versões conhecidas é maior (a mais curta ganha zeros no fim): -1, 0 ou 1.</summary>
    public static int Comparar(IReadOnlyList<string> a, IReadOnlyList<string> b)
    {
        ArgumentNullException.ThrowIfNull(a);
        ArgumentNullException.ThrowIfNull(b);
        for (int i = 0; i < Math.Max(a.Count, b.Count); i++)
        {
            int resultado = CompararNumero(i < a.Count ? a[i] : "0", i < b.Count ? b[i] : "0");
            if (resultado != 0)
            {
                return resultado;
            }
        }

        return 0;
    }

    private static bool CabeNaClausula(IReadOnlyList<string> instalada, string clausula)
    {
        string? operador = Operadores.FirstOrDefault(o => clausula.StartsWith(o, StringComparison.Ordinal));
        if (operador is null)
        {
            return false;
        }

        string resto = clausula[operador.Length..].Trim();
        bool soOComeco = operador is "==" or "!=" && resto.EndsWith(".*", StringComparison.Ordinal);
        if (soOComeco)
        {
            resto = resto[..^2];
        }

        IReadOnlyList<string>? alvo = NumerosEstritos(resto);
        if (alvo is null)
        {
            return false;
        }

        int comparacao = Comparar(instalada, alvo);
        return operador switch
        {
            "==" => soOComeco ? Comeca(instalada, alvo) : comparacao == 0,
            "!=" => soOComeco ? !Comeca(instalada, alvo) : comparacao != 0,
            ">=" => comparacao >= 0,
            "<=" => comparacao <= 0,
            ">" => comparacao > 0,
            "<" => comparacao < 0,
            // ~=2.1 é >=2.1 e ==2.*; como no pip, precisa de pelo menos dois números.
            _ => alvo.Count >= 2 && comparacao >= 0 && Comeca(instalada, alvo.Take(alvo.Count - 1).ToList()),
        };
    }

    /// <summary>A versão da faixa: só números separados por ponto (<c>16</c>, <c>2.1.3</c>).</summary>
    private static IReadOnlyList<string>? NumerosEstritos(string texto)
    {
        if (texto.Length == 0)
        {
            return null;
        }

        string[] partes = texto.Split('.');
        return partes.All(parte => parte.Length > 0 && parte.All(char.IsAsciiDigit)) ? partes.Select(SemZerosAEsquerda).ToList() : null;
    }

    private static bool Comeca(IReadOnlyList<string> instalada, IReadOnlyList<string> comeco)
    {
        for (int i = 0; i < comeco.Count; i++)
        {
            if (CompararNumero(i < instalada.Count ? instalada[i] : "0", comeco[i]) != 0)
            {
                return false;
            }
        }

        return true;
    }

    private static int CompararNumero(string a, string b)
    {
        int porTamanho = a.Length.CompareTo(b.Length);
        return porTamanho != 0 ? porTamanho : Math.Sign(string.CompareOrdinal(a, b));
    }

    private static string SemZerosAEsquerda(string digitos)
    {
        string sem = digitos.TrimStart('0');
        return sem.Length == 0 ? "0" : sem;
    }
}
