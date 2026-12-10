using System.Diagnostics;
using System.Text;
using System.Text.RegularExpressions;
using Biason.Agent.Comum;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Execucao;

/// <summary>Roda um passo do preparo do Python (criar o venv, o pip, o teste de import). Nos testes, um falso: nunca o Python de verdade.</summary>
public delegate Task RodarPassoDoPython(string executavel, IReadOnlyList<string> argumentos, string passo, CancellationToken cancelamento);

/// <summary>
/// O Python de cada versão de automação (plano, seções 7.4 e 9.1; ADR-035). Tudo vem do pacote assinado da automação:
/// <list type="bullet">
/// <item><c>.python-version</c>: a versão exata do Python (o runtime assinado <c>python</c> dessa versão, baixado do Portal
/// e conferido como qualquer pacote);</item>
/// <item><c>requirements.txt</c> com <c>--hash</c> e a pasta <c>wheels\</c>: as dependências, instaladas só dali
/// (<c>--no-index --require-hashes --only-binary :all:</c>, nada compilado, nada da internet).</item>
/// </list>
/// O venv fica em <c>ambientes\&lt;hash&gt;\</c> (curto: ver <see cref="PastaDoAmbiente"/>), montado uma vez por versão (o pip do próprio runtime) e
/// marcado como pronto só depois do teste de import. O código da automação entra pelo <c>.pth</c> apontando para a pasta
/// conferida do pacote. A automação roda com <c>-I</c> (nada do PATH, das variáveis PYTHON* nem da pasta do usuário) e
/// <c>-B</c> (não grava <c>__pycache__</c> na pasta conferida).
/// </summary>
public sealed class AmbientesPython
{
    public const string ArquivoDaVersao = ".python-version";
    public const string ArquivoDasDependencias = "requirements.txt";
    public const string PastaDasWheels = "wheels";
    public const string ChaveDoRuntime = "python";

    private static readonly TimeSpan PrazoDeCadaPasso = TimeSpan.FromMinutes(10);
    private const int MaximoDaSaidaNoErro = 1500;
    private static readonly Regex DependenciaFixada = new(
        @"\A[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9,._-]+\])?\s*==\s*[A-Za-z0-9][A-Za-z0-9.!+_-]*(?:\s*;[A-Za-z0-9 ._()'<>=!""\t-]+)?(?:\s+--hash=sha256:[a-fA-F0-9]{64})+\z",
        RegexOptions.NonBacktracking | RegexOptions.CultureInvariant);

    private readonly PacotesDeAutomacao _pacotes;
    private readonly Registro _registro;
    private readonly RodarPassoDoPython _rodar;
    private readonly SemaphoreSlim _umPorVez = new(1, 1);

    /// <param name="rodar">Só nos testes: quem roda cada passo (o padrão abre o processo do Python).</param>
    public AmbientesPython(PacotesDeAutomacao pacotes, Registro registro, RodarPassoDoPython? rodar = null)
    {
        _pacotes = pacotes;
        _registro = registro;
        _rodar = rodar ?? RodarAsync;
    }

    /// <summary>O <c>python.exe</c> do venv da versão, pronto (monta na primeira vez).</summary>
    public Task<string> PrepararAsync(PortalHttps portal, string sessao, PacoteInstalado pacote, string modulo, CancellationToken cancelamento) =>
        PrepararAsync(portal, sessao, pacote, modulo, null, cancelamento);

    /// <param name="andamentoDoRuntime">O download e a conferência do runtime Python (o preparo antecipado conta ao Portal).</param>
    public async Task<string> PrepararAsync(PortalHttps portal, string sessao, PacoteInstalado pacote, string modulo,
                                            AndamentoDoPreparo? andamentoDoRuntime, CancellationToken cancelamento)
    {
        PacoteInstalado runtime = await RuntimeAsync(portal, sessao, pacote, andamentoDoRuntime, null, cancelamento);
        return (await AmbienteAsync(pacote, runtime, modulo, cancelamento)).Python;
    }

    /// <summary>
    /// Fase 4, etapa <c>pre_instalacao</c>: o runtime Python assinado que o pacote pede (<c>.python-version</c>), baixado do
    /// Portal e conferido como qualquer pacote (ou só conferido, se já estava no disco).
    /// </summary>
    public Task<PacoteInstalado> RuntimeAsync(PortalHttps portal, string sessao, PacoteInstalado pacote, AndamentoDoPreparo? andamento,
                                              PassosDoPacote? passos, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        return _pacotes.PrepararRuntimeAsync(portal, sessao, ChaveDoRuntime, VersaoPedida(pacote.Pasta), andamento, passos, cancelamento);
    }

    /// <summary>O venv da versão já está montado e marcado como pronto (a etapa <c>dependencias</c> é reaproveitada).</summary>
    public bool Pronto(PacoteInstalado pacote)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        string venv = PastaDoAmbiente(pacote);
        return File.Exists(Path.Combine(venv, "Scripts", "python.exe")) && File.Exists(venv + ".pronto")
            && File.ReadAllText(venv + ".pronto") == $"python {VersaoPedida(pacote.Pasta)}";
    }

    /// <summary>
    /// Fase 4, etapa <c>dependencias</c>: o venv da versão com as wheels do pacote (sem internet, conferidas por hash) e o
    /// teste de import do módulo da entrada. <c>JaEstava</c>: já estava montado e marcado como pronto.
    /// </summary>
    public async Task<(string Python, bool JaEstava)> AmbienteAsync(PacoteInstalado pacote, PacoteInstalado runtime, string modulo,
                                                                    CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        ArgumentNullException.ThrowIfNull(runtime);
        string versao = VersaoPedida(pacote.Pasta);
        string venv = PastaDoAmbiente(pacote);
        string pronto = venv + ".pronto";
        string python = Path.Combine(venv, "Scripts", "python.exe");
        string marca = $"python {versao}";

        await _umPorVez.WaitAsync(cancelamento);
        try
        {
            if (File.Exists(python) && File.Exists(pronto) && File.ReadAllText(pronto) == marca)
            {
                return (python, true);
            }

            Directory.CreateDirectory(_pacotes.PastaDosAmbientes); // o instalador cria; sem ele (testes, console), aqui
            File.Delete(pronto);
            PacotesDeAutomacao.ApagarPasta(venv);
            string pythonDoRuntime = Path.Combine(runtime.Pasta, "python.exe");
            if (!File.Exists(pythonDoRuntime))
            {
                throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED", $"o runtime python {versao} não tem python.exe");
            }

            var cronometro = Stopwatch.StartNew();
            await _rodar(pythonDoRuntime, ["-B", "-s", "-m", "venv", venv], "criar o venv", cancelamento);
            string dependencias = Path.Combine(pacote.Pasta, ArquivoDasDependencias);
            if (File.Exists(dependencias))
            {
                string wheels = Path.Combine(pacote.Pasta, PastaDasWheels);
                if (!Directory.Exists(wheels))
                {
                    throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED", $"o pacote tem {ArquivoDasDependencias} mas não a pasta {PastaDasWheels}");
                }

                ConferirDependencias(dependencias);
                await _rodar(
                    python,
                    ["-B", "-s", "-m", "pip", "install", "--isolated", "--no-index", "--find-links", wheels, "--require-hashes", "--only-binary", ":all:",
                     "--no-deps", "--no-cache-dir", "--disable-pip-version-check", "--no-input", "--no-warn-script-location", "-r", dependencias],
                    "instalar as dependências",
                    cancelamento);
            }

            string sitePackages = Path.Combine(venv, "Lib", "site-packages");
            string raiz = Path.GetFullPath(pacote.Pasta);
            string application = Path.Combine(raiz, "application");
            File.WriteAllLines(Path.Combine(sitePackages, "biason-pacote.pth"), [raiz, application], new UTF8Encoding(false));
            string principal = modulo.Split('.')[0];
            await _rodar(
                python,
                ["-B", "-I", "-S", "-c",
                 "import sys; from importlib.machinery import PathFinder; sys.exit(0 if PathFinder.find_spec(sys.argv[1], sys.argv[2:]) else 3)",
                 principal, raiz, application, sitePackages],
                $"achar o módulo {principal}",
                cancelamento);
            File.WriteAllText(pronto, marca);
            _registro.Info("python.venv_pronto", "venv da versão montado", new
            {
                chave = pacote.Manifesto.Manifesto.Chave,
                versao = pacote.Manifesto.Manifesto.Versao,
                python = versao,
                com_dependencias = File.Exists(dependencias),
                segundos = Math.Round(cronometro.Elapsed.TotalSeconds, 1),
            });
            return (python, false);
        }
        finally
        {
            _umPorVez.Release();
        }
    }

    internal static void ConferirDependencias(string arquivo)
    {
        string texto = Regex.Replace(File.ReadAllText(arquivo), @"\\[ \t]*\r?\n", " ");
        foreach (string linha in texto.Split('\n'))
        {
            string requisito = linha.Split('#', 2)[0].Trim();
            if (requisito.Length != 0 && !DependenciaFixada.IsMatch(requisito))
            {
                throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED",
                    "requirements.txt deve listar apenas versões exatas e hashes SHA-256 das wheels locais");
            }
        }
    }

    /// <summary>
    /// O venv da versão: <c>ambientes\&lt;12 letras do SHA-256 de chave/versão&gt;</c>, curto de propósito. O Playwright tem
    /// caminhos de mais de 130 caracteres dentro do <c>site-packages</c>; sob <c>automacoes\&lt;chave&gt;\&lt;versão&gt;\venv</c>
    /// uma chave longa passava do limite de 260 do Windows e o pip falhava.
    /// </summary>
    public string PastaDoAmbiente(PacoteInstalado pacote)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        return PastaDoAmbiente(_pacotes.PastaDosAmbientes, pacote.Manifesto.Manifesto.Chave, pacote.Manifesto.Manifesto.Versao);
    }

    /// <summary>O venv de uma versão pela chave e pela versão (o inventário confere se está pronto).</summary>
    public static string PastaDoAmbiente(string pastaDosAmbientes, string chave, string versao)
    {
        byte[] resumo = System.Security.Cryptography.SHA256.HashData(Encoding.UTF8.GetBytes($"{chave}/{versao}"));
        return Path.Combine(pastaDosAmbientes, Convert.ToHexStringLower(resumo)[..12]);
    }

    /// <summary>A versão do Python que o pacote assinado pede (<c>.python-version</c>, só <c>x.y.z</c>).</summary>
    public static string VersaoPedida(string pastaDoPacote)
    {
        string arquivo = Path.Combine(pastaDoPacote, ArquivoDaVersao);
        if (!File.Exists(arquivo))
        {
            throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", $"o pacote não diz qual Python usa (falta {ArquivoDaVersao})");
        }

        string versao = File.ReadLines(arquivo).Select(linha => linha.Trim()).FirstOrDefault(linha => linha.Length > 0 && !linha.StartsWith('#')) ?? "";
        string[] partes = versao.Split('.');
        if (partes.Length != 3 || partes.Any(parte => parte.Length is 0 or > 4 || !parte.All(char.IsAsciiDigit)))
        {
            throw new FalhaDoPacote("RUNTIME_UNAVAILABLE", $"{ArquivoDaVersao} precisa da versão exata (3.13.9)");
        }

        return versao;
    }

    private async Task RodarAsync(string executavel, IReadOnlyList<string> argumentos, string passo, CancellationToken cancelamento)
    {
        _registro.Info("python.passo", "preparando o Python da versão", new { passo });
        var inicio = new ProcessStartInfo(executavel)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            // stdin próprio, fechado logo: herdar o do núcleo (um pipe com leitura pendente, no console) trava o Python na
            // partida.
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
            WorkingDirectory = Path.GetDirectoryName(executavel)!,
        };
        foreach (string argumento in argumentos)
        {
            inicio.ArgumentList.Add(argumento);
        }

        // Nada de configuração de fora: as variáveis PYTHON*, PIP_* e VIRTUAL_ENV não chegam (o pip ainda roda com
        // --isolated). Sem -I aqui de propósito: os Pythons filhos (o ensurepip do venv, o pip) herdam o
        // PYTHONDONTWRITEBYTECODE e não gravam __pycache__ na pasta conferida do runtime, que mudaria a lista de arquivos.
        foreach (string nome in inicio.Environment.Keys.Where(nome => nome.StartsWith("PYTHON", StringComparison.OrdinalIgnoreCase)
                     || nome.StartsWith("PIP_", StringComparison.OrdinalIgnoreCase) || nome.Equals("VIRTUAL_ENV", StringComparison.OrdinalIgnoreCase)).ToList())
        {
            inicio.Environment.Remove(nome);
        }

        inicio.Environment["PYTHONUTF8"] = "1";
        inicio.Environment["PYTHONDONTWRITEBYTECODE"] = "1";
        inicio.Environment["PYTHONNOUSERSITE"] = "1";
        inicio.Environment["PIP_CONFIG_FILE"] = "nul";
        using var processo = new Process { StartInfo = inicio };
        var saida = new StringBuilder();
        processo.OutputDataReceived += (_, linha) => Guardar(saida, linha.Data);
        processo.ErrorDataReceived += (_, linha) => Guardar(saida, linha.Data);
        try
        {
            processo.Start();
        }
        catch (System.ComponentModel.Win32Exception ex)
        {
            throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED", $"não deu para {passo}: {ex.Message}");
        }

        processo.StandardInput.Close();
        processo.BeginOutputReadLine();
        processo.BeginErrorReadLine();
        using var prazo = CancellationTokenSource.CreateLinkedTokenSource(cancelamento);
        prazo.CancelAfter(PrazoDeCadaPasso);
        try
        {
            await processo.WaitForExitAsync(prazo.Token);
        }
        catch (OperationCanceledException)
        {
            processo.Kill(entireProcessTree: true);
            cancelamento.ThrowIfCancellationRequested();
            throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED", $"{passo}: passou de {PrazoDeCadaPasso.TotalMinutes} min");
        }

        processo.WaitForExit();
        if (processo.ExitCode != 0)
        {
            string texto;
            lock (saida)
            {
                texto = saida.ToString();
            }

            texto = texto.Length > MaximoDaSaidaNoErro ? texto[^MaximoDaSaidaNoErro..] : texto;
            throw new FalhaDoPacote("RUNTIME_PREPARATION_FAILED", $"não deu para {passo} (código {processo.ExitCode}): {texto.Trim()}");
        }
    }

    private static void Guardar(StringBuilder saida, string? linha)
    {
        if (linha is null)
        {
            return;
        }

        lock (saida)
        {
            if (saida.Length < 64_000)
            {
                saida.AppendLine(linha);
            }
        }
    }
}
