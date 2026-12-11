using System.Diagnostics;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Comum;
using Biason.Agent.Core.Portal;

namespace Biason.Agent.Core.Execucao;

/// <summary>Roda um passo do preparo do Python e devolve a saída (stdout e stderr juntos). Nos testes, um falso: nunca o Python de verdade.</summary>
public delegate Task<string> RodarPassoDoPython(string executavel, IReadOnlyList<string> argumentos, string passo, CancellationToken cancelamento);

/// <summary>Um passo do Python saiu com código diferente de zero (a saída vai junto, para a causa e o log).</summary>
public sealed class PassoDoPythonFalhou(string passo, int codigo, string saida) : Exception($"{passo}: código {codigo}")
{
    public string Passo { get; } = passo;

    public int CodigoDeSaida { get; } = codigo;

    public string Saida { get; } = saida;
}

/// <summary>
/// O Python de cada versão de automação (ADR-035; Agent 0.5.0, ADR-063). Tudo vem do pacote assinado da automação:
/// <list type="bullet">
/// <item><c>.python-version</c>: a versão exata do Python (o runtime assinado <c>python</c> dessa versão, baixado do Portal
/// e conferido como qualquer pacote);</item>
/// <item><c>requirements.txt</c> com <c>--hash</c> e a pasta <c>wheels\</c>: as dependências, instaladas só dali
/// (<c>--no-index --require-hashes --only-binary :all:</c>, nada compilado, nada da internet).</item>
/// </list>
/// <para>
/// O ambiente fica em <c>ambientes\&lt;hash&gt;\</c> (curto: ver <see cref="PastaDoAmbiente(PacoteInstalado)"/>) e é montado
/// sem o pip dentro (<c>venv --without-pip</c>): quem instala é o pip que vem no próprio runtime
/// (<c>Lib\ensurepip\_bundled\pip-*.whl</c>), apontado para o ambiente com <c>--python</c>. Depois, <c>pip check</c>
/// (as dependências de cada pacote, as transitivas também, estão no ambiente) e a busca do módulo da entrada pelo nome
/// completo, com o mesmo <c>sys.path</c> da execução (o Python do ambiente com <c>-I</c>, que lê os <c>.pth</c>).
/// </para>
/// <para>
/// A identidade do ambiente (<see cref="IdentidadeDoAmbiente"/>) é gravada no <c>.pronto</c> só no fim: o hash assinado do
/// pacote, a versão e o hash do runtime e o hash do <c>requirements.txt</c>. Ambiente com outra identidade, sem o
/// <c>python.exe</c>, sem o runtime de origem ou sem algum pacote instalado é montado de novo (corrompido ou incompatível),
/// nunca reaproveitado. Nada cai no Python da máquina.
/// </para>
/// </summary>
public sealed class AmbientesPython
{
    public const string ArquivoDaVersao = ".python-version";
    public const string ArquivoDasDependencias = "requirements.txt";
    public const string PastaDasWheels = "wheels";
    public const string ChaveDoRuntime = "python";
    public const string FormatoDaIdentidade = "biason-ambiente/1";

    /// <summary>Os códigos de erro do preparo do Python (contracts/errors/v1/catalogo.json).</summary>
    public const string RuntimeInvalido = "RUNTIME_INVALID";
    public const string AmbienteNaoCriado = "ENVIRONMENT_CREATION_FAILED";
    public const string DependenciasNaoInstaladas = "DEPENDENCY_INSTALL_FAILED";
    public const string DependenciasIncompletas = "DEPENDENCY_CHECK_FAILED";
    public const string ModuloNaoEncontrado = "ENTRY_MODULE_NOT_FOUND";

    private static readonly TimeSpan PrazoDeCadaPasso = TimeSpan.FromMinutes(10);
    private const int MaximoDaSaidaNoErro = 1500;
    private const int MaximoDaSaidaNoLog = 6000;
    private static readonly Regex DependenciaFixada = new(
        @"\A[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9,._-]+\])?\s*==\s*[A-Za-z0-9][A-Za-z0-9.!+_-]*(?:\s*;[A-Za-z0-9 ._()'<>=!""\t-]+)?(?:\s+--hash=sha256:[a-fA-F0-9]{64})+\z",
        RegexOptions.NonBacktracking | RegexOptions.CultureInvariant);

    /// <summary>
    /// Procura o módulo da entrada como a execução vai procurar (o Python do ambiente, com <c>-I</c>, lê os <c>.pth</c>) e diz
    /// em JSON onde achou, ou por que não achou, com o <c>sys.path</c> usado.
    /// </summary>
    internal const string ScriptDoModulo =
        "import json, sys, traceback, importlib.util\n" +
        "nome = sys.argv[1]\n" +
        "r = {'modulo': nome, 'python': sys.version.split()[0], 'prefixo': sys.prefix, 'sys_path': sys.path}\n" +
        "try:\n" +
        "    spec = importlib.util.find_spec(nome)\n" +
        "    r['achou'] = spec is not None\n" +
        "    r['origem'] = (spec.origin if spec else None)\n" +
        "except BaseException as e:\n" +
        "    r['achou'] = False\n" +
        "    r['erro'] = type(e).__name__ + ': ' + str(e)\n" +
        "    r['traceback'] = traceback.format_exc()[-3000:]\n" +
        "print('BIASON-MODULO ' + json.dumps(r, ensure_ascii=False))\n" +
        "sys.exit(0 if r['achou'] else 3)\n";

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
    /// Etapa <c>pre_instalacao</c>: o runtime Python assinado que o pacote pede (<c>.python-version</c>), baixado do
    /// Portal e conferido como qualquer pacote (ou só conferido, se já estava no disco).
    /// </summary>
    public Task<PacoteInstalado> RuntimeAsync(PortalHttps portal, string sessao, PacoteInstalado pacote, AndamentoDoPreparo? andamento,
                                              PassosDoPacote? passos, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        return _pacotes.PrepararRuntimeAsync(portal, sessao, ChaveDoRuntime, VersaoPedida(pacote.Pasta), andamento, passos, cancelamento);
    }

    /// <summary>O venv da versão já está montado e marcado como pronto (pode ser reaproveitado se a identidade conferir).</summary>
    public bool Pronto(PacoteInstalado pacote)
    {
        ArgumentNullException.ThrowIfNull(pacote);
        string venv = PastaDoAmbiente(pacote);
        return File.Exists(Path.Combine(venv, "Scripts", "python.exe")) && File.Exists(venv + ".pronto");
    }

    /// <summary>
    /// Etapa <c>dependencias</c>: o venv da versão com as wheels do pacote (sem internet, conferidas por hash), o
    /// <c>pip check</c> e o módulo da entrada encontrado. <c>JaEstava</c>: já estava montado, com a mesma identidade e inteiro.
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
        string chave = pacote.Manifesto.Manifesto.Chave;
        string versaoDaAutomacao = pacote.Manifesto.Manifesto.Versao;

        await _umPorVez.WaitAsync(cancelamento);
        try
        {
            string dependencias = Path.Combine(pacote.Pasta, ArquivoDasDependencias);
            IReadOnlyList<(string Nome, string Versao)> fixadas = File.Exists(dependencias) ? ConferirDependencias(dependencias) : [];
            IdentidadeDoAmbiente identidade = IdentidadeDoAmbiente.Da(pacote, runtime, versao, dependencias, modulo);
            string? motivo = MotivoParaMontar(venv, pronto, python, identidade);
            if (motivo is null)
            {
                return (python, true);
            }

            if (File.Exists(pronto) || Directory.Exists(venv))
            {
                _registro.Aviso("python.ambiente_refeito", $"o ambiente de {chave} {versaoDaAutomacao} será montado de novo: {motivo}",
                    new { chave, versao = versaoDaAutomacao, motivo });
            }

            Directory.CreateDirectory(_pacotes.PastaDosAmbientes); // o instalador cria; sem ele (testes, console), aqui
            File.Delete(pronto);
            PacotesDeAutomacao.ApagarPasta(venv);
            string pythonDoRuntime = Path.Combine(runtime.Pasta, "python.exe");
            if (!File.Exists(pythonDoRuntime))
            {
                throw new FalhaDoPacote(RuntimeInvalido, $"o runtime python {versao} não tem python.exe");
            }

            string pip = PipDoRuntime(runtime.Pasta, versao);
            var cronometro = Stopwatch.StartNew();
            await Passo(chave, versaoDaAutomacao, AmbienteNaoCriado, pythonDoRuntime,
                ["-I", "-B", "-m", "venv", "--without-pip", venv], "criar o ambiente isolado (venv)", cancelamento);
            if (!File.Exists(python))
            {
                throw new FalhaDoPacote(AmbienteNaoCriado, $"o venv foi criado sem Scripts\\python.exe em {venv}");
            }

            if (fixadas.Count > 0)
            {
                string wheels = Path.Combine(pacote.Pasta, PastaDasWheels);
                if (!Directory.Exists(wheels))
                {
                    throw new FalhaDoPacote(DependenciasNaoInstaladas, $"o pacote tem {ArquivoDasDependencias} mas não a pasta {PastaDasWheels}");
                }

                await Passo(chave, versaoDaAutomacao, DependenciasNaoInstaladas, pythonDoRuntime,
                    ["-I", "-B", pip + "/pip", "--python", python, "install", "--isolated", "--no-index", "--find-links", wheels, "--require-hashes",
                     "--only-binary", ":all:", "--no-deps", "--no-cache-dir", "--disable-pip-version-check", "--no-input", "--no-warn-script-location",
                     "-r", dependencias],
                    "instalar as dependências (só das wheels do pacote, conferidas por hash)", cancelamento);
                await Passo(chave, versaoDaAutomacao, DependenciasIncompletas, pythonDoRuntime,
                    ["-I", "-B", pip + "/pip", "--python", python, "check", "--isolated", "--disable-pip-version-check", "--no-input"],
                    "conferir as dependências (pip check)", cancelamento);
            }

            string sitePackages = Path.Combine(venv, "Lib", "site-packages");
            File.WriteAllLines(Path.Combine(sitePackages, "biason-pacote.pth"), CaminhosDoCodigo(pacote.Pasta), new UTF8Encoding(false));
            if (!string.IsNullOrWhiteSpace(modulo))
            {
                await ConferirModuloAsync(chave, versaoDaAutomacao, python, modulo, cancelamento);
            }

            identidade = identidade with
            {
                Instalados = Directory.EnumerateDirectories(sitePackages, "*.dist-info").Select(Path.GetFileName).OfType<string>().Order(StringComparer.Ordinal).ToList(),
            };
            if (identidade.Instalados.Count < fixadas.Count)
            {
                throw new FalhaDoPacote(DependenciasNaoInstaladas,
                    $"o pip terminou sem erro, mas só {identidade.Instalados.Count} de {fixadas.Count} pacotes estão no ambiente");
            }

            File.WriteAllText(pronto, identidade.ParaJson(DateTimeOffset.UtcNow), new UTF8Encoding(false));
            _registro.Info("python.venv_pronto", "ambiente da versão montado e conferido", new
            {
                chave,
                versao = versaoDaAutomacao,
                python = versao,
                identidade = identidade.Resumo,
                dependencias = fixadas.Count,
                segundos = Math.Round(cronometro.Elapsed.TotalSeconds, 1),
            });
            return (python, false);
        }
        finally
        {
            _umPorVez.Release();
        }
    }

    /// <summary>Os caminhos do código da automação no <c>sys.path</c>: a raiz do pacote, <c>application\</c> e <c>src\</c> (o que existir).</summary>
    internal static IReadOnlyList<string> CaminhosDoCodigo(string pastaDoPacote)
    {
        string raiz = Path.GetFullPath(pastaDoPacote);
        var caminhos = new List<string> { raiz };
        foreach (string sub in new[] { "src", "application" })
        {
            string caminho = Path.Combine(raiz, sub);
            if (Directory.Exists(caminho))
            {
                caminhos.Add(caminho);
            }
        }

        return caminhos;
    }

    /// <summary>Por que o ambiente precisa ser montado (ou <c>null</c>: está inteiro e com a mesma identidade).</summary>
    private static string? MotivoParaMontar(string venv, string pronto, string python, IdentidadeDoAmbiente identidade)
    {
        if (!File.Exists(pronto))
        {
            return Directory.Exists(venv) ? "montagem anterior interrompida (sem a marca de pronto)" : "ainda não existe";
        }

        if (!File.Exists(python))
        {
            return "corrompido: falta Scripts\\python.exe";
        }

        IdentidadeDoAmbiente? gravada = IdentidadeDoAmbiente.Ler(pronto);
        if (gravada is null)
        {
            return "marca de pronto de uma versão anterior do Agent (sem a identidade)";
        }

        if (gravada.Resumo != identidade.Resumo)
        {
            return "incompatível: o pacote, o runtime ou as dependências mudaram";
        }

        string? home = LerHome(Path.Combine(venv, "pyvenv.cfg"));
        if (home is null || !File.Exists(Path.Combine(home, "python.exe")))
        {
            return "corrompido: o runtime de origem (home do pyvenv.cfg) não está mais na máquina";
        }

        string sitePackages = Path.Combine(venv, "Lib", "site-packages");
        foreach (string instalado in gravada.Instalados)
        {
            if (!Directory.Exists(Path.Combine(sitePackages, instalado)))
            {
                return $"corrompido: falta {instalado}";
            }
        }

        return File.Exists(Path.Combine(sitePackages, "biason-pacote.pth")) ? null : "corrompido: falta o biason-pacote.pth";
    }

    private static string? LerHome(string pyvenvCfg)
    {
        if (!File.Exists(pyvenvCfg))
        {
            return null;
        }

        foreach (string linha in File.ReadLines(pyvenvCfg))
        {
            string[] partes = linha.Split('=', 2);
            if (partes.Length == 2 && partes[0].Trim().Equals("home", StringComparison.OrdinalIgnoreCase))
            {
                return partes[1].Trim();
            }
        }

        return null;
    }

    /// <summary>O pip que vem no runtime (<c>Lib\ensurepip\_bundled\pip-*.whl</c>): o ambiente não leva pip.</summary>
    private static string PipDoRuntime(string pastaDoRuntime, string versao)
    {
        string pasta = Path.Combine(pastaDoRuntime, "Lib", "ensurepip", "_bundled");
        string? roda = Directory.Exists(pasta) ? Directory.EnumerateFiles(pasta, "pip-*.whl").Order(StringComparer.Ordinal).LastOrDefault() : null;
        return roda ?? throw new FalhaDoPacote(RuntimeInvalido,
            $"o runtime python {versao} não traz o pip (Lib\\ensurepip\\_bundled\\pip-*.whl): sem ele não há como instalar as dependências");
    }

    private async Task ConferirModuloAsync(string chave, string versao, string python, string modulo, CancellationToken cancelamento)
    {
        string saida;
        try
        {
            saida = await _rodar(python, ["-I", "-B", "-X", "utf8", "-c", ScriptDoModulo, modulo], $"achar o módulo {modulo}", cancelamento);
        }
        catch (PassoDoPythonFalhou ex)
        {
            saida = ex.Saida;
        }

        JsonObject? resultado = LerResultadoDoModulo(saida);
        if (resultado?["achou"]?.GetValue<bool>() == true)
        {
            return;
        }

        string erro = resultado?["erro"]?.GetValue<string>() is { Length: > 0 } texto ? texto : "o módulo não está em nenhum caminho do sys.path";
        string caminhos = resultado?["sys_path"] is JsonArray lista
            ? string.Join("; ", lista.Select(n => n?.GetValue<string>()).Where(c => c is not null && c.Contains("pacote", StringComparison.OrdinalIgnoreCase)))
            : "";
        _registro.Erro("python.modulo_nao_encontrado", $"o módulo da entrada {modulo} não foi encontrado no ambiente", new
        {
            chave,
            versao,
            modulo,
            erro,
            sys_path = resultado?["sys_path"]?.DeepClone(),
            traceback = resultado?["traceback"]?.GetValue<string>(),
            saida = resultado is null ? Cauda(saida, MaximoDaSaidaNoLog) : null,
        });
        throw new FalhaDoPacote(ModuloNaoEncontrado,
            $"o módulo da entrada {modulo} não foi encontrado: {erro}" + (caminhos.Length > 0 ? $" (código procurado em: {caminhos})" : ""));
    }

    internal static JsonObject? LerResultadoDoModulo(string saida)
    {
        foreach (string linha in saida.Split('\n').Reverse())
        {
            const string Prefixo = "BIASON-MODULO ";
            string limpa = linha.Trim();
            if (limpa.StartsWith(Prefixo, StringComparison.Ordinal))
            {
                try
                {
                    return JsonNode.Parse(limpa[Prefixo.Length..]) as JsonObject;
                }
                catch (JsonException)
                {
                    return null;
                }
            }
        }

        return null;
    }

    /// <summary>Roda um passo; saindo com erro, a causa completa vai para o log e a ponta dela para a falha (o Portal mostra).</summary>
    private async Task Passo(string chave, string versao, string codigo, string executavel, IReadOnlyList<string> argumentos, string passo,
                             CancellationToken cancelamento)
    {
        try
        {
            await _rodar(executavel, argumentos, passo, cancelamento);
        }
        catch (PassoDoPythonFalhou ex)
        {
            string causa = UltimasLinhasUteis(ex.Saida);
            _registro.Erro("python.passo_falhou", $"não deu para {passo}", new
            {
                chave,
                versao,
                codigo,
                passo,
                codigo_de_saida = ex.CodigoDeSaida,
                saida = Cauda(ex.Saida, MaximoDaSaidaNoLog),
            });
            throw new FalhaDoPacote(codigo, $"não deu para {passo} (código {ex.CodigoDeSaida}): {(causa.Length > 0 ? causa : "o processo não escreveu nada")}");
        }
    }

    /// <summary>As últimas linhas que dizem algo (o pip põe a causa no fim; linhas de "Processing ..." não ajudam).</summary>
    internal static string UltimasLinhasUteis(string saida)
    {
        string[] linhas = saida.Split('\n', StringSplitOptions.TrimEntries | StringSplitOptions.RemoveEmptyEntries)
            .Where(l => !l.StartsWith("Processing ", StringComparison.Ordinal) && !l.StartsWith("[notice]", StringComparison.Ordinal))
            .ToArray();
        string texto = string.Join(" | ", linhas.TakeLast(6));
        return Cauda(texto, MaximoDaSaidaNoErro);
    }

    private static string Cauda(string texto, int maximo) => texto.Length > maximo ? "…" + texto[^maximo..] : texto;

    /// <summary>Confere o <c>requirements.txt</c> (só <c>nome==versão</c> com hash) e devolve o que ele fixa.</summary>
    internal static IReadOnlyList<(string Nome, string Versao)> ConferirDependencias(string arquivo)
    {
        string texto = Regex.Replace(File.ReadAllText(arquivo), @"\\[ \t]*\r?\n", " ");
        var fixadas = new List<(string, string)>();
        foreach (string linha in texto.Split('\n'))
        {
            string requisito = linha.Split('#', 2)[0].Trim();
            if (requisito.Length == 0)
            {
                continue;
            }

            if (!DependenciaFixada.IsMatch(requisito))
            {
                throw new FalhaDoPacote(DependenciasNaoInstaladas,
                    $"requirements.txt deve listar apenas versões exatas e hashes SHA-256 das wheels locais (linha: {Cauda(requisito, 120)})");
            }

            string semMarcador = requisito.Split(';', 2)[0];
            string[] partes = semMarcador.Split("==", 2);
            string nome = Regex.Replace(partes[0], @"\[.*\]", "").Trim();
            string versao = partes[1].Trim().Split((char[])[' ', '\t'], 2)[0];
            if (!requisito.Contains(';'))
            {
                fixadas.Add((nome, versao)); // com marcador de ambiente, pode não se aplicar a esta máquina: não entra na conferência
            }
        }

        return fixadas;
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
        byte[] resumo = SHA256.HashData(Encoding.UTF8.GetBytes($"{chave}/{versao}"));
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

    private async Task<string> RodarAsync(string executavel, IReadOnlyList<string> argumentos, string passo, CancellationToken cancelamento)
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
        // --isolated). O PYTHONDONTWRITEBYTECODE também vale para os Pythons filhos (o pip com --python relança no
        // ambiente): nenhum __pycache__ na pasta conferida do runtime, que mudaria a lista de arquivos.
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
            throw new PassoDoPythonFalhou(passo, -1, $"não deu para abrir {executavel}: {ex.Message}");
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
            throw new PassoDoPythonFalhou(passo, -1, $"passou de {PrazoDeCadaPasso.TotalMinutes} min e foi encerrado");
        }

        processo.WaitForExit();
        string texto;
        lock (saida)
        {
            texto = saida.ToString();
        }

        if (processo.ExitCode != 0)
        {
            throw new PassoDoPythonFalhou(passo, processo.ExitCode, texto);
        }

        return texto;
    }

    private static void Guardar(StringBuilder saida, string? linha)
    {
        if (linha is null)
        {
            return;
        }

        lock (saida)
        {
            if (saida.Length < 256_000)
            {
                saida.AppendLine(linha);
            }
        }
    }
}

/// <summary>
/// Quem é o ambiente de uma versão: o que entrou nele. Dois ambientes com o mesmo <see cref="Resumo"/> são iguais; qualquer
/// mudança no pacote assinado, no runtime ou nas dependências muda o resumo e o ambiente é montado de novo.
/// </summary>
public sealed record IdentidadeDoAmbiente(
    string Chave,
    string Versao,
    string? PacoteSha256,
    string Python,
    string? RuntimeSha256,
    string? DependenciasSha256,
    string Modulo)
{
    /// <summary>As pastas <c>*.dist-info</c> que o pip deixou no ambiente (conferidas a cada reaproveitamento).</summary>
    public IReadOnlyList<string> Instalados { get; init; } = [];

    public string Resumo
    {
        get
        {
            string texto = string.Join('\n', AmbientesPython.FormatoDaIdentidade, Chave, Versao, PacoteSha256 ?? "-", Python, RuntimeSha256 ?? "-",
                DependenciasSha256 ?? "-", Modulo);
            return Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(texto)));
        }
    }

    public static IdentidadeDoAmbiente Da(PacoteInstalado pacote, PacoteInstalado runtime, string python, string arquivoDeDependencias, string modulo)
    {
        string? dependenciasSha = File.Exists(arquivoDeDependencias)
            ? Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(arquivoDeDependencias)))
            : null;
        return new IdentidadeDoAmbiente(pacote.Manifesto.Manifesto.Chave, pacote.Manifesto.Manifesto.Versao, pacote.Manifesto.Manifesto.Pacote?.Sha256,
            python, runtime.Manifesto.Manifesto.Pacote?.Sha256, dependenciasSha, modulo);
    }

    public string ParaJson(DateTimeOffset montadoEm) => new JsonObject
    {
        ["formato"] = AmbientesPython.FormatoDaIdentidade,
        ["resumo"] = Resumo,
        ["chave"] = Chave,
        ["versao"] = Versao,
        ["pacote_sha256"] = PacoteSha256,
        ["python"] = Python,
        ["runtime_sha256"] = RuntimeSha256,
        ["dependencias_sha256"] = DependenciasSha256,
        ["modulo"] = Modulo,
        ["instalados"] = new JsonArray(Instalados.Select(d => (JsonNode?)d).ToArray()),
        ["montado_em"] = Tempo.Formatar(montadoEm),
    }.ToJsonString();

    /// <summary>A identidade gravada no <c>.pronto</c> (<c>null</c>: marca antiga, sem identidade, ou ilegível).</summary>
    public static IdentidadeDoAmbiente? Ler(string arquivo)
    {
        try
        {
            if (JsonNode.Parse(File.ReadAllText(arquivo)) is not JsonObject json || json["formato"]?.GetValue<string>() != AmbientesPython.FormatoDaIdentidade)
            {
                return null;
            }

            var instalados = (json["instalados"] as JsonArray ?? [])
                .Select(n => n?.GetValue<string>())
                .Where(n => n is { Length: > 0 } && !n.Contains('/') && !n.Contains('\\') && n != "..")
                .OfType<string>()
                .ToList();
            return new IdentidadeDoAmbiente(Texto(json, "chave") ?? "", Texto(json, "versao") ?? "", Texto(json, "pacote_sha256"), Texto(json, "python") ?? "",
                Texto(json, "runtime_sha256"), Texto(json, "dependencias_sha256"), Texto(json, "modulo") ?? "") { Instalados = instalados };
        }
        catch (Exception ex) when (ex is JsonException or IOException or InvalidOperationException or FormatException)
        {
            return null;
        }
    }

    private static string? Texto(JsonObject json, string campo) => json[campo] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;
}
