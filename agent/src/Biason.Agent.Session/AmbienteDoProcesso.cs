using System.Text;
using Biason.Agent.Comum.Sessao;

namespace Biason.Agent.Session;

/// <summary>
/// O ambiente de cada processo lançado: uma base mínima e segura, mais o que o núcleo mandou. O ambiente do host
/// nunca vai junto (nem o PATH dele). As pastas vêm do Windows (pastas conhecidas), não de variáveis que o usuário
/// possa ter mudado.
/// </summary>
internal static class AmbienteDoProcesso
{
    public static SortedDictionary<string, string> Base(string pastaTemporaria)
    {
        string windows = Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        string system32 = Environment.GetFolderPath(Environment.SpecialFolder.System);
        var ambiente = new SortedDictionary<string, string>(StringComparer.OrdinalIgnoreCase)
        {
            ["SystemRoot"] = windows,
            ["windir"] = windows,
            ["SystemDrive"] = Path.GetPathRoot(windows)!.TrimEnd('\\'),
            ["ComSpec"] = Path.Combine(system32, "cmd.exe"),
            ["PATH"] = string.Join(';', system32, windows, Path.Combine(system32, "Wbem"), Path.Combine(system32, @"WindowsPowerShell\v1.0")),
            ["PATHEXT"] = ".COM;.EXE;.BAT;.CMD",
            ["TEMP"] = pastaTemporaria,
            ["TMP"] = pastaTemporaria,
            ["USERPROFILE"] = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            ["APPDATA"] = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            ["LOCALAPPDATA"] = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            ["ProgramData"] = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
            ["ALLUSERSPROFILE"] = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData),
            ["ProgramFiles"] = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
            ["ProgramFiles(x86)"] = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),
            ["CommonProgramFiles"] = Environment.GetFolderPath(Environment.SpecialFolder.CommonProgramFiles),
            ["COMPUTERNAME"] = Environment.MachineName,
            ["USERNAME"] = Environment.UserName,
            ["USERDOMAIN"] = Environment.UserDomainName,
            ["OS"] = "Windows_NT",
            ["NUMBER_OF_PROCESSORS"] = Environment.ProcessorCount.ToString(System.Globalization.CultureInfo.InvariantCulture),
            ["PROCESSOR_ARCHITECTURE"] = Environment.Is64BitOperatingSystem ? "AMD64" : "x86",
        };
        foreach (string chave in ambiente.Where(p => string.IsNullOrEmpty(p.Value)).Select(p => p.Key).ToList())
        {
            ambiente.Remove(chave);
        }

        return ambiente;
    }

    /// <summary>Junta a base com o que o núcleo mandou (o núcleo pode sobrepor) e confere nomes e valores.</summary>
    public static SortedDictionary<string, string> Montar(string pastaTemporaria, IReadOnlyDictionary<string, string> doNucleo)
    {
        SortedDictionary<string, string> ambiente = Base(pastaTemporaria);
        foreach ((string nome, string valor) in doNucleo)
        {
            if (string.IsNullOrEmpty(nome) || nome.Contains('=', StringComparison.Ordinal) || nome.Contains('\0', StringComparison.Ordinal)
                || valor is null || valor.Contains('\0', StringComparison.Ordinal))
            {
                // Sem o valor na mensagem: ele pode ser segredo.
                throw new RecusaDoLancamento(CodigosDeFalha.PedidoInvalido, "variável de ambiente com nome ou valor inválido");
            }

            ambiente[nome] = valor;
        }

        return ambiente;
    }

    /// <summary>O bloco que o <c>CreateProcessW</c> espera: <c>NOME=valor\0...\0\0</c>, em ordem.</summary>
    public static char[] Bloco(SortedDictionary<string, string> ambiente)
    {
        var bloco = new StringBuilder();
        foreach ((string nome, string valor) in ambiente)
        {
            bloco.Append(nome).Append('=').Append(valor).Append('\0');
        }

        if (bloco.Length == 0)
        {
            bloco.Append('\0');
        }

        bloco.Append('\0');
        return bloco.ToString().ToCharArray();
    }
}

/// <summary>Monta a linha de comando pelas regras do Windows (as do <c>CommandLineToArgvW</c>).</summary>
internal static class LinhaDeComando
{
    public const int TamanhoMaximo = 32766;

    public static string Montar(string executavel, IReadOnlyList<string> argumentos)
    {
        var linha = new StringBuilder();
        // O programa (argv[0]) não segue as regras de barra; só não pode ter aspas (o caminho já foi conferido).
        linha.Append('"').Append(executavel).Append('"');
        foreach (string argumento in argumentos)
        {
            if (argumento is null || argumento.Contains('\0', StringComparison.Ordinal))
            {
                throw new RecusaDoLancamento(CodigosDeFalha.PedidoInvalido, "argumento inválido");
            }

            linha.Append(' ');
            Citar(linha, argumento);
        }

        if (linha.Length > TamanhoMaximo)
        {
            throw new RecusaDoLancamento(CodigosDeFalha.PedidoInvalido, "linha de comando longa demais");
        }

        return linha.ToString();
    }

    private static void Citar(StringBuilder linha, string argumento)
    {
        if (argumento.Length > 0 && argumento.IndexOfAny([' ', '\t', '\n', '\v', '"']) < 0)
        {
            linha.Append(argumento);
            return;
        }

        linha.Append('"');
        int barras = 0;
        foreach (char c in argumento)
        {
            if (c == '\\')
            {
                barras++;
                continue;
            }

            if (c == '"')
            {
                linha.Append('\\', (barras * 2) + 1);
            }
            else
            {
                linha.Append('\\', barras);
            }

            barras = 0;
            linha.Append(c);
        }

        linha.Append('\\', barras * 2);
        linha.Append('"');
    }
}
