using Biason.Agent.Confianca;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// Como rodar uma versão, lido só do manifesto assinado (<c>entrada</c>, <c>contracts/release/v1</c>): o Portal nunca
/// manda caminho nem linha de comando (S3). PowerShell e <c>.exe</c> vêm no pacote, assinados como os outros; o PowerShell
/// é o do Windows, chamado com <c>-NoProfile</c>. Python: o do venv da versão (<see cref="AmbientesPython"/>), com <c>-I</c>
/// (isolado), <c>-B</c> (sem <c>__pycache__</c> na pasta conferida) e <c>-X utf8</c> (o <c>-I</c> ignora o PYTHONUTF8; a
/// saída chega certa ao diagnóstico).
/// </summary>
public sealed record EntradaDaAutomacao(string Modo, string Tipo, string? Caminho, string? Modulo, string? Funcao, IReadOnlyList<string> Argumentos)
{
    public static string PowerShell => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "WindowsPowerShell", "v1.0", "powershell.exe");

    /// <summary>Python fala com o Agent pelo canal (SDK); PowerShell e <c>.exe</c>, pela saída (cada linha vira um log).</summary>
    public bool UsaOCanal => Tipo is "python-module" or "python-function" or "local";

    /// <summary>
    /// Pasta local (Fase 5b): sem manifesto assinado; o comando é o que a pessoa confirmou na janela (Python, com o SDK
    /// pelo canal). Aqui só o modo, que vem da oferta.
    /// </summary>
    public static EntradaDaAutomacao Local(string? modoDaOferta) => new(
        GerenteDeExecucoes.ModoDa(modoDaOferta) switch
        {
            GerenteDeExecucoes.ModoDaVaga.Tela => "tela",
            GerenteDeExecucoes.ModoDaVaga.Navegador => "navegador",
            _ => "segundo_plano",
        },
        "local",
        null,
        null,
        null,
        []);

    public static EntradaDaAutomacao Do(Manifesto manifesto)
    {
        ArgumentNullException.ThrowIfNull(manifesto);
        Entrada entrada = manifesto.Entrada
            ?? throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, "o manifesto assinado não diz como rodar (sem entrada)");
        string modo = entrada.Modo switch
        {
            ModoDaEntrada.Tela => "tela",
            ModoDaEntrada.Navegador => "navegador",
            _ => "segundo_plano",
        };
        string tipo = entrada.Tipo switch
        {
            TipoDaEntrada.PowershellScript => "powershell-script",
            TipoDaEntrada.Executable => "executable",
            TipoDaEntrada.PythonModule => "python-module",
            _ => "python-function",
        };
        return new EntradaDaAutomacao(modo, tipo, entrada.Caminho, entrada.Modulo, entrada.Funcao, entrada.Argumentos ?? []);
    }

    /// <summary>O executável e os argumentos, com os caminhos dentro da pasta conferida do pacote.</summary>
    /// <param name="python">O <c>python.exe</c> do venv da versão (só nos tipos Python).</param>
    public (string Executavel, IReadOnlyList<string> Argumentos) Comando(string pastaDoPacote, string? python = null)
    {
        switch (Tipo)
        {
            case "local":
                return ("", []); // a janela lança o comando que a pessoa confirmou
            case "powershell-script":
                return (PowerShell, ["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", NoPacote(pastaDoPacote), .. Argumentos]);
            case "executable":
                return (NoPacote(pastaDoPacote), Argumentos);
            case "python-module":
                return (Python(python), ["-I", "-B", "-X", "utf8", "-m", Identificador(Modulo), .. Argumentos]);
            case "python-function":
                // A linha é fixa; o módulo e a função entram como argumentos (já conferidos como identificadores no contrato).
                return (Python(python), ["-I", "-B", "-X", "utf8", "-c", ChamarFuncao, Identificador(Modulo), Identificador(Funcao), .. Argumentos]);
            default:
                throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, $"tipo de entrada desconhecido: {Tipo}");
        }
    }

    /// <summary>
    /// Para <c>python-function</c>: importa o módulo, tira o módulo e a função de <c>sys.argv</c> (a automação vê só os
    /// argumentos dela) e chama; o retorno inteiro vira o código de saída.
    /// </summary>
    public const string ChamarFuncao =
        "import importlib, sys; m, f = sys.argv[1], sys.argv[2]; sys.argv = [m] + sys.argv[3:]; "
        + "r = getattr(importlib.import_module(m), f)(); sys.exit(r if isinstance(r, int) else 0)";

    private static string Python(string? python) =>
        python is not null && File.Exists(python) ? python : throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", "o venv da versão não está pronto");

    private static string Identificador(string? nome)
    {
        bool valido = !string.IsNullOrEmpty(nome) && nome.Split('.').All(parte =>
            parte.Length > 0 && (char.IsAsciiLetter(parte[0]) || parte[0] == '_') && parte.All(c => char.IsAsciiLetterOrDigit(c) || c == '_'));
        return valido ? nome! : throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, "módulo ou função da entrada fora do formato");
    }

    private string NoPacote(string pastaDoPacote)
    {
        string raiz = Path.GetFullPath(pastaDoPacote);
        string caminho = Path.GetFullPath(Path.Combine(raiz, Caminho ?? throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, "entrada sem caminho")));
        if (!caminho.StartsWith(raiz + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase) || !File.Exists(caminho))
        {
            throw new FalhaDoPacote(CodigosDeErro.EntradaInvalida, "o caminho da entrada não está no pacote");
        }

        return caminho;
    }
}
