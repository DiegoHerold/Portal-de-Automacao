using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// O ambiente Python de cada versão (Agent 0.5.0, ADR-063): identidade verificável, montagem sem o pip dentro, causa
/// inteira quando um passo falha, reaproveitamento só do que confere e conserto do que estragou. Os passos são falsos aqui
/// (nada roda), fora o <see cref="Com_o_python_de_verdade_monta_instala_sem_internet_e_reaproveita"/>, que usa o runtime
/// de verdade quando a variável <c>BIASON_TESTE_RUNTIME_PYTHON</c> aponta para ele (extraído do runtime.zip assinado).
/// </summary>
public sealed class AmbientesPythonTests : IDisposable
{
    private const string Chave = "dominio.integracao_contabil";
    private const string Versao = "0.4.0";
    private const string Python = "3.12.10";

    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;
    private readonly PacotesDeAutomacao _pacotes;
    private readonly List<(string Passo, string Executavel, IReadOnlyList<string> Argumentos)> _passos = [];
    private Func<string, IReadOnlyList<string>, string>? _responder;

    public AmbientesPythonTests()
    {
        var relogio = new RelogioDeTeste(new DateTimeOffset(2026, 12, 10, 12, 0, 0, TimeSpan.Zero));
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", relogio, noConsole: false, noWindows: false);
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = Path.Combine(_pasta.Caminho, "dados"),
            NomeDaMaquina = "TESTE",
            Hostname = "teste",
            ArquivoDaRaiz = Path.Combine(_pasta.Caminho, "raiz.pem"),
        };
        _pacotes = new PacotesDeAutomacao(config, relogio, _registro);
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }

    [Fact]
    public async Task Monta_sem_pip_no_ambiente_instala_com_o_pip_do_runtime_confere_e_grava_a_identidade()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: true);
        AmbientesPython python = Ambientes();

        (string executavel, bool jaEstava) = await python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None);

        Assert.False(jaEstava);
        Assert.Equal(["criar o ambiente isolado (venv)", "instalar as dependências (só das wheels do pacote, conferidas por hash)",
                      "conferir as dependências (pip check)", "achar o módulo dominio_folha.pela_janela"], _passos.Select(p => p.Passo));
        Assert.Contains("--without-pip", _passos[0].Argumentos);
        // Quem instala é o pip do runtime, apontado para o ambiente (o ambiente não leva pip).
        Assert.EndsWith("pip-25.0.1-py3-none-any.whl/pip", _passos[1].Argumentos[2]);
        Assert.Equal(["--python", executavel], _passos[1].Argumentos.Skip(3).Take(2));
        Assert.Contains("--require-hashes", _passos[1].Argumentos);
        Assert.Contains("--no-index", _passos[1].Argumentos);
        // O módulo é procurado pelo nome completo, no Python do ambiente com -I (o mesmo sys.path da execução).
        Assert.Equal(executavel, _passos[3].Executavel);
        Assert.Equal(Path.Combine(runtime.Pasta, "python.exe"), _passos[1].Executavel);
        Assert.Equal(["-I", "-B", "-X", "utf8", "-c"], _passos[3].Argumentos.Take(5));
        Assert.Equal("dominio_folha.pela_janela", _passos[3].Argumentos[^1]);

        // src\ entra no sys.path junto com a raiz (o layout da Integração Contábil).
        string pth = File.ReadAllText(Path.Combine(python.PastaDoAmbiente(pacote), "Lib", "site-packages", "biason-pacote.pth"));
        Assert.Contains(Path.Combine(pacote.Pasta, "src"), pth);

        JsonObject marca = JsonNode.Parse(File.ReadAllText(python.PastaDoAmbiente(pacote) + ".pronto"))!.AsObject();
        Assert.Equal(AmbientesPython.FormatoDaIdentidade, marca["formato"]!.GetValue<string>());
        Assert.Equal(new string('a', 64), marca["pacote_sha256"]!.GetValue<string>());
        Assert.Equal(new string('b', 64), marca["runtime_sha256"]!.GetValue<string>());
        Assert.Equal(["pyyaml-6.0.3.dist-info"], marca["instalados"]!.AsArray().Select(n => n!.GetValue<string>()));
    }

    [Fact]
    public async Task Reaproveita_so_com_a_mesma_identidade_e_inteiro()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: true);
        AmbientesPython python = Ambientes();
        await python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None);
        _passos.Clear();

        Assert.True((await python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None)).JaEstava);
        Assert.Empty(_passos);

        // Outro runtime (mesma versão, outro hash): incompatível, montado de novo.
        PacoteInstalado outroRuntime = runtime with { Manifesto = Verificado(TipoDePublicacao.Runtime, "python", Python, new string('c', 64)) };
        Assert.False((await python.AmbienteAsync(pacote, outroRuntime, "dominio_folha.pela_janela", CancellationToken.None)).JaEstava);
        Assert.Contains(Linhas(), l => l.Contains("python.ambiente_refeito") && l.Contains("o runtime ou as depend"));

        // Um pacote instalado sumiu: corrompido, montado de novo.
        _passos.Clear();
        Directory.Delete(Path.Combine(python.PastaDoAmbiente(pacote), "Lib", "site-packages", "pyyaml-6.0.3.dist-info"));
        Assert.False((await python.AmbienteAsync(pacote, outroRuntime, "dominio_folha.pela_janela", CancellationToken.None)).JaEstava);
        Assert.Contains(Linhas(), l => l.Contains("corrompido: falta pyyaml-6.0.3.dist-info"));
        Assert.NotEmpty(_passos);
    }

    [Fact]
    public async Task Marca_de_pronto_antiga_sem_identidade_e_montagem_interrompida_sao_refeitas()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: false);
        AmbientesPython python = Ambientes();
        string venv = python.PastaDoAmbiente(pacote);
        Directory.CreateDirectory(Path.Combine(venv, "Scripts"));
        File.WriteAllBytes(Path.Combine(venv, "Scripts", "python.exe"), []);
        File.WriteAllText(venv + ".pronto", $"python {Python}"); // a marca do Agent 0.4.0

        Assert.False((await python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None)).JaEstava);
        Assert.Contains(Linhas(), l => l.Contains("sem a identidade"));

        File.Delete(venv + ".pronto"); // caiu no meio da montagem
        _passos.Clear();
        Assert.False((await python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None)).JaEstava);
        Assert.Contains(Linhas(), l => l.Contains("montagem anterior interrompida"));
    }

    [Fact]
    public async Task Pip_que_falha_leva_a_causa_do_fim_da_saida_e_nao_marca_pronto()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: true);
        _responder = (passo, _) => passo.StartsWith("instalar", StringComparison.Ordinal)
            ? throw new PassoDoPythonFalhou(passo, 1,
                "Processing c:\\wheels\\pyyaml-6.0.3-cp312-cp312-win_amd64.whl\nERROR: THESE PACKAGES DO NOT MATCH THE HASHES FROM THE REQUIREMENTS FILE.\n    pyyaml==6.0.3 from c:\\wheels\\pyyaml.whl:\n        Expected sha256 aaa\n             Got        bbb\n")
            : null!;
        AmbientesPython python = Ambientes();

        FalhaDoPacote falha = await Assert.ThrowsAsync<FalhaDoPacote>(() => python.AmbienteAsync(pacote, runtime, "dominio_folha.pela_janela", CancellationToken.None));

        Assert.Equal(AmbientesPython.DependenciasNaoInstaladas, falha.Codigo);
        Assert.Contains("DO NOT MATCH THE HASHES", falha.Message);
        Assert.Contains("Got        bbb", falha.Message);
        Assert.DoesNotContain("Processing", falha.Message);
        Assert.False(File.Exists(python.PastaDoAmbiente(pacote) + ".pronto"));
        Assert.Contains(Linhas(), l => l.Contains("python.passo_falhou") && l.Contains("DEPENDENCY_INSTALL_FAILED") && l.Contains("Expected sha256 aaa"));
    }

    [Fact]
    public async Task Modulo_que_nao_existe_diz_o_erro_e_onde_procurou()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: false);
        _responder = (passo, _) => passo.StartsWith("achar o módulo", StringComparison.Ordinal)
            ? throw new PassoDoPythonFalhou(passo, 3,
                "BIASON-MODULO " + new JsonObject
                {
                    ["modulo"] = "dominio_folha.nao_existe",
                    ["achou"] = false,
                    ["erro"] = "ModuleNotFoundError: No module named 'dominio_folha'",
                    ["sys_path"] = new JsonArray(@"C:\ProgramData\Portal Biason\automacoes\x\0.4.0\pacote", @"C:\ProgramData\Portal Biason\ambientes\abc\Lib\site-packages"),
                    ["traceback"] = "Traceback (most recent call last): ...",
                }.ToJsonString())
            : null!;
        AmbientesPython python = Ambientes();

        FalhaDoPacote falha = await Assert.ThrowsAsync<FalhaDoPacote>(() => python.AmbienteAsync(pacote, runtime, "dominio_folha.nao_existe", CancellationToken.None));

        Assert.Equal(AmbientesPython.ModuloNaoEncontrado, falha.Codigo);
        Assert.Contains("ModuleNotFoundError: No module named 'dominio_folha'", falha.Message);
        Assert.Contains(@"automacoes\x\0.4.0\pacote", falha.Message);
        Assert.Contains(Linhas(), l => l.Contains("python.modulo_nao_encontrado") && l.Contains("Traceback"));
    }

    [Fact]
    public async Task Runtime_sem_o_pip_embutido_e_runtime_invalido_e_nada_cai_no_python_da_maquina()
    {
        (PacoteInstalado pacote, PacoteInstalado runtime) = Pacotes(comDependencias: true);
        Directory.Delete(Path.Combine(runtime.Pasta, "Lib"), recursive: true);

        FalhaDoPacote falha = await Assert.ThrowsAsync<FalhaDoPacote>(() => Ambientes().AmbienteAsync(pacote, runtime, "m", CancellationToken.None));

        Assert.Equal(AmbientesPython.RuntimeInvalido, falha.Codigo);
        Assert.Contains("não traz o pip", falha.Message);
        Assert.Empty(_passos);
    }

    [Fact]
    public void A_causa_util_pula_o_ruido_do_pip()
    {
        string causa = AmbientesPython.UltimasLinhasUteis("Processing a.whl\nProcessing b.whl\n[notice] A new release of pip\nERROR: x\n");
        Assert.Equal("ERROR: x", causa);
        Assert.Null(AmbientesPython.LerResultadoDoModulo("nada aqui"));
    }

    /// <summary>
    /// Com o runtime de verdade (Python 3.12.10 assinado, extraído): monta o ambiente sem internet, instala uma wheel nativa
    /// conferida por hash, acha o módulo num layout <c>src\</c>, reaproveita e conserta. Sem a variável, não roda (o CI não
    /// tem o runtime de 13 MB).
    /// </summary>
    [Fact]
    public async Task Com_o_python_de_verdade_monta_instala_sem_internet_e_reaproveita()
    {
        string? pastaDoRuntime = Environment.GetEnvironmentVariable("BIASON_TESTE_RUNTIME_PYTHON");
        string? wheels = Environment.GetEnvironmentVariable("BIASON_TESTE_WHEELS");
        if (pastaDoRuntime is null || wheels is null || !File.Exists(Path.Combine(pastaDoRuntime, "python.exe")))
        {
            return;
        }

        string roda = Directory.EnumerateFiles(wheels, "pyyaml-*-cp312-*win_amd64.whl").Single();
        string pastaDoPacote = Path.Combine(_pasta.Caminho, "pacote-real");
        Directory.CreateDirectory(Path.Combine(pastaDoPacote, "wheels"));
        Directory.CreateDirectory(Path.Combine(pastaDoPacote, "src", "robo"));
        File.Copy(roda, Path.Combine(pastaDoPacote, "wheels", Path.GetFileName(roda)));
        string hash = Convert.ToHexStringLower(SHA256.HashData(File.ReadAllBytes(roda)));
        string versaoDaRoda = Path.GetFileName(roda).Split('-')[1];
        File.WriteAllText(Path.Combine(pastaDoPacote, ".python-version"), Python + "\n");
        File.WriteAllText(Path.Combine(pastaDoPacote, "requirements.txt"), $"pyyaml=={versaoDaRoda} --hash=sha256:{hash}\n");
        File.WriteAllText(Path.Combine(pastaDoPacote, "src", "robo", "__init__.py"), "");
        File.WriteAllText(Path.Combine(pastaDoPacote, "src", "robo", "entrada.py"), "import yaml\n");
        var pacote = new PacoteInstalado(pastaDoPacote, Verificado(TipoDePublicacao.Automacao, Chave, Versao, new string('a', 64)));
        var runtime = new PacoteInstalado(pastaDoRuntime, Verificado(TipoDePublicacao.Runtime, "python", Python, new string('b', 64)));
        var python = new AmbientesPython(_pacotes, _registro);

        (string executavel, bool jaEstava) = await python.AmbienteAsync(pacote, runtime, "robo.entrada", CancellationToken.None);
        Assert.False(jaEstava);
        string venv = python.PastaDoAmbiente(pacote);
        Assert.False(Directory.Exists(Path.Combine(venv, "Lib", "site-packages", "pip")), "o ambiente não leva pip");
        Assert.True(Directory.Exists(Path.Combine(venv, "Lib", "site-packages", "yaml")));
        Assert.True((await python.AmbienteAsync(pacote, runtime, "robo.entrada", CancellationToken.None)).JaEstava);

        // Módulo errado: a causa real do Python, com o sys.path.
        File.Delete(venv + ".pronto");
        FalhaDoPacote falha = await Assert.ThrowsAsync<FalhaDoPacote>(() => python.AmbienteAsync(pacote, runtime, "robo.nao_existe", CancellationToken.None));
        Assert.Equal(AmbientesPython.ModuloNaoEncontrado, falha.Codigo);
        Assert.Contains("robo.nao_existe", falha.Message);

        // Wheel adulterada: o hash não confere e a causa vem do pip.
        File.WriteAllText(Path.Combine(pastaDoPacote, "requirements.txt"), $"pyyaml=={versaoDaRoda} --hash=sha256:{new string('0', 64)}\n");
        falha = await Assert.ThrowsAsync<FalhaDoPacote>(() => python.AmbienteAsync(pacote, runtime, "robo.entrada", CancellationToken.None));
        Assert.Equal(AmbientesPython.DependenciasNaoInstaladas, falha.Codigo);
        Assert.Contains("HASH", falha.Message, StringComparison.OrdinalIgnoreCase);
        Assert.True(File.Exists(executavel)); // o venv ficou, sem a marca de pronto: a próxima volta monta de novo
        Assert.False(File.Exists(venv + ".pronto"));
    }

    private AmbientesPython Ambientes() => new(_pacotes, _registro, (executavel, argumentos, passo, _) =>
    {
        _passos.Add((passo, executavel, argumentos));
        if (_responder?.Invoke(passo, argumentos) is { } resposta)
        {
            return Task.FromResult(resposta);
        }

        if (passo.StartsWith("criar o ambiente", StringComparison.Ordinal))
        {
            string venv = argumentos[^1];
            Directory.CreateDirectory(Path.Combine(venv, "Scripts"));
            File.WriteAllBytes(Path.Combine(venv, "Scripts", "python.exe"), []);
            Directory.CreateDirectory(Path.Combine(venv, "Lib", "site-packages"));
            File.WriteAllText(Path.Combine(venv, "pyvenv.cfg"), $"home = {Path.GetDirectoryName(executavel)}\n");
        }
        else if (passo.StartsWith("instalar", StringComparison.Ordinal))
        {
            string python = argumentos[4];
            Directory.CreateDirectory(Path.Combine(Path.GetDirectoryName(Path.GetDirectoryName(python))!, "Lib", "site-packages", "pyyaml-6.0.3.dist-info"));
        }
        else if (passo.StartsWith("achar o módulo", StringComparison.Ordinal))
        {
            return Task.FromResult("BIASON-MODULO {\"achou\": true, \"sys_path\": []}\n");
        }

        return Task.FromResult("");
    });

    private (PacoteInstalado Pacote, PacoteInstalado Runtime) Pacotes(bool comDependencias)
    {
        string pastaDoPacote = Path.Combine(_pasta.Caminho, "pacote");
        Directory.CreateDirectory(Path.Combine(pastaDoPacote, "src", "dominio_folha"));
        File.WriteAllText(Path.Combine(pastaDoPacote, ".python-version"), Python + "\n");
        if (comDependencias)
        {
            Directory.CreateDirectory(Path.Combine(pastaDoPacote, "wheels"));
            File.WriteAllText(Path.Combine(pastaDoPacote, "requirements.txt"), $"pyyaml==6.0.3 --hash=sha256:{new string('d', 64)}\n");
        }

        string pastaDoRuntime = Path.Combine(_pasta.Caminho, "runtime");
        Directory.CreateDirectory(Path.Combine(pastaDoRuntime, "Lib", "ensurepip", "_bundled"));
        File.WriteAllBytes(Path.Combine(pastaDoRuntime, "python.exe"), []);
        File.WriteAllBytes(Path.Combine(pastaDoRuntime, "Lib", "ensurepip", "_bundled", "pip-25.0.1-py3-none-any.whl"), []);
        return (new PacoteInstalado(pastaDoPacote, Verificado(TipoDePublicacao.Automacao, Chave, Versao, new string('a', 64))),
                new PacoteInstalado(pastaDoRuntime, Verificado(TipoDePublicacao.Runtime, "python", Python, new string('b', 64))));
    }

    private static ManifestoVerificado Verificado(TipoDePublicacao tipo, string chave, string versao, string sha256) =>
        new(new Manifesto(tipo, chave, versao, "0.0.0", DateTimeOffset.UnixEpoch, null, new PacoteDeclarado(sha256, 1), null, null, null), "0000000000000000",
            new string('0', 64));

    /// <summary>As linhas do log (o registro grava e descarrega a cada linha, com o arquivo compartilhado para leitura).</summary>
    private List<string> Linhas()
    {
        string pasta = Path.Combine(_pasta.Caminho, "logs");
        return Directory.Exists(pasta)
            ? Directory.EnumerateFiles(pasta).SelectMany(arquivo => LerCompartilhado(arquivo)).ToList()
            : [];
    }

    private static IEnumerable<string> LerCompartilhado(string arquivo)
    {
        using var fluxo = new FileStream(arquivo, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        using var leitor = new StreamReader(fluxo, Encoding.UTF8);
        return leitor.ReadToEnd().Split('\n');
    }
}
