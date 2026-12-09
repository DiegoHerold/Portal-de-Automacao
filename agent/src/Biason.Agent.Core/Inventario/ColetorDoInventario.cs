using System.Globalization;
using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Execucao;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Inventario;

/// <summary>
/// O perfil e o inventário da máquina (<c>agent.profile.updated</c>, Fase 3, ADR-058): sistema, processador, memória,
/// discos e o que a máquina tem (programas, executáveis, runtimes, navegadores, drivers ODBC, serviços e as automações
/// preparadas). O Portal cruza com os requisitos das automações antes de distribuir.
/// <para>
/// <b>Sem dados pessoais:</b> só o <c>HKLM</c> (nada do perfil de quem usa a máquina), nenhum caminho (dos executáveis vai
/// só o nome; os que estão em perfis de usuário ficam de fora), nenhum nome de pessoa (a conta do serviço só sai se for
/// uma conta do Windows, como <c>LOCAL SERVICE</c>) e nenhum conteúdo de arquivo. Cada lista respeita o
/// <c>maxItems</c> e cada texto o <c>maxLength</c> do contrato, e a mensagem inteira cabe nos 256 KB de
/// <c>limits.json</c> (passou: as listas maiores perdem o fim).
/// </para>
/// </summary>
public sealed partial class ColetorDoInventario
{
    /// <summary>O payload cabe aqui (o limite do tipo menos a folga do envelope).</summary>
    public static readonly int LimiteDoPayload = P.MaximoDe("agent.profile.updated") - 2_048;

    /// <summary>A conferência antes de preparar usa o inventário de no máximo isto.</summary>
    public static readonly TimeSpan IdadeParaConferir = TimeSpan.FromMinutes(5);

    public const int MaximoDeProgramas = 800;
    public const int MaximoDeExecutaveis = 300;
    public const int MaximoDeRuntimes = 60;
    public const int MaximoDeNavegadores = 10;
    public const int MaximoDeDrivers = 100;
    public const int MaximoDeServicos = 600;
    public const int MaximoDeAutomacoes = 400;
    public const int MaximoDeVolumes = 26;

    private const string Desinstalar = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall";
    private const string CaminhosDosProgramas = @"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths";
    private const string VersaoDoWindows = @"SOFTWARE\Microsoft\Windows NT\CurrentVersion";

    private static readonly DateTimeOffset InicioDasRevisoes = new(2026, 1, 1, 0, 0, 0, TimeSpan.Zero);

    /// <summary>Executável de navegador → chave do contrato.</summary>
    private static readonly (string Executavel, string Chave)[] Navegadores = [("chrome.exe", "chrome"), ("msedge.exe", "edge"), ("firefox.exe", "firefox")];

    private readonly IFonteDoInventario _fonte;
    private readonly string _dados;
    private readonly string _hostname;
    private readonly TimeProvider _relogio;
    private readonly Func<DateTimeOffset> _agoraNoPortal;
    private readonly Registro? _registro;
    private readonly Lock _trava = new();
    private (JsonObject Perfil, DateTimeOffset Em)? _ultimo;

    /// <param name="agoraNoPortal">O relógio do Portal (o <c>observed_at</c>); sem ele, o de <paramref name="relogio"/>.</param>
    public ColetorDoInventario(IFonteDoInventario fonte, string pastaDeDados, string hostname, TimeProvider relogio,
                               Func<DateTimeOffset>? agoraNoPortal = null, Registro? registro = null)
    {
        _fonte = fonte;
        _dados = pastaDeDados;
        _hostname = hostname;
        _relogio = relogio;
        _agoraNoPortal = agoraNoPortal ?? relogio.GetUtcNow;
        _registro = registro;
    }

    /// <summary>O inventário de agora (e guarda para <see cref="Recente"/>).</summary>
    public JsonObject Coletar()
    {
        JsonObject perfil = Montar();
        lock (_trava)
        {
            _ultimo = ((JsonObject)perfil.DeepClone(), _relogio.GetUtcNow());
        }

        return perfil;
    }

    /// <summary>O último inventário, se tem no máximo <paramref name="idadeMaxima"/>; senão, um novo.</summary>
    public JsonObject Recente(TimeSpan idadeMaxima)
    {
        lock (_trava)
        {
            if (_ultimo is { } ultimo && _relogio.GetUtcNow() - ultimo.Em <= idadeMaxima)
            {
                return (JsonObject)ultimo.Perfil.DeepClone();
            }
        }

        return Coletar();
    }

    private JsonObject Montar()
    {
        DateTimeOffset agora = _agoraNoPortal();
        var perfil = new JsonObject
        {
            ["observed_at"] = Tempo.Formatar(agora),
            ["revision"] = Math.Max(1, (long)(agora - InicioDasRevisoes).TotalSeconds),
            ["hostname"] = Hostname(),
        };
        Parte("sistema", () => Sistema(perfil));

        var inventario = new JsonObject();
        Dictionary<string, string?> executaveis = new(StringComparer.OrdinalIgnoreCase);
        Parte("programas", () => inventario["programas"] = Programas());
        Parte("executaveis", () => inventario["executaveis"] = Executaveis(executaveis));
        Parte("runtimes", () => inventario["runtimes"] = Runtimes(executaveis));
        Parte("navegadores", () => inventario["navegadores"] = NavegadoresAchados(executaveis));
        Parte("drivers_odbc", () => inventario["drivers_odbc"] = DriversOdbc());
        Parte("servicos", () => inventario["servicos"] = Servicos());
        Parte("automacoes", () => inventario["automacoes"] = Automacoes());
        Parte("conta", () =>
        {
            inventario["conta_do_servico"] = NomeDaConta(_fonte.Conta());
            inventario["servico_e_administrador"] = _fonte.ContaEAdministradora();
        });
        Parte("pasta_de_dados", () =>
        {
            var pasta = new JsonObject { ["gravavel"] = _fonte.Gravavel(Path.Combine(_dados, "recebidos")) };
            if (_fonte.LivreMb(_dados) is long livre)
            {
                pasta["livre_mb"] = Math.Max(0, livre);
            }

            inventario["pasta_de_dados"] = pasta;
        });
        perfil["inventario"] = inventario;

        Caber(perfil, LimiteDoPayload);
        return perfil;
    }

    /// <summary>Uma parte que falha não derruba as outras (o inventário vai sem ela).</summary>
    private void Parte(string nome, Action montar)
    {
        try
        {
            montar();
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or System.Security.SecurityException
                                       or InvalidOperationException or ArgumentException or FormatException or OverflowException)
        {
            _registro?.Aviso("inventario.parte_falhou", "uma parte do inventário não pôde ser lida", new { parte = nome, tipo = ex.GetType().Name });
        }
    }

    private string Hostname()
    {
        string nome = _hostname.Trim();
        if (nome.Length <= 253 && FormatoDoHostname().IsMatch(nome))
        {
            return nome;
        }

        string limpo = Configuracao.LimparNome(nome.Split('.')[0], permitirPonto: false).Replace('_', '-').ToLowerInvariant();
        return limpo.Length > 63 ? limpo[..63] : limpo;
    }

    private void Sistema(JsonObject perfil)
    {
        IReadOnlyDictionary<string, object>? windows = _fonte.Valores(VistaDoRegistro.Nativa, VersaoDoWindows);
        string? build = Texto(windows, "CurrentBuild") ?? Texto(windows, "CurrentBuildNumber");
        long? numeroDoBuild = long.TryParse(build, NumberStyles.None, CultureInfo.InvariantCulture, out long n) ? n : null;
        if (Texto(windows, "ProductName") is { } produto)
        {
            // O registro do Windows 11 ainda diz "Windows 10" no ProductName; o build diz qual é.
            if (numeroDoBuild >= 22000 && produto.StartsWith("Windows 10", StringComparison.OrdinalIgnoreCase))
            {
                produto = "Windows 11" + produto["Windows 10".Length..];
            }

            string? exibida = Texto(windows, "DisplayVersion");
            Por(perfil, "operating_system", TextoDoContrato.Limpo(exibida is null ? produto : $"{produto} {exibida}", 100));
        }

        if (build is not null)
        {
            string versao = Inteiro(windows, "CurrentMajorVersionNumber") is { } maior && Inteiro(windows, "CurrentMinorVersionNumber") is { } menor
                ? $"{maior}.{menor}.{build}"
                : build;
            Por(perfil, "operating_system_version", TextoDoContrato.Limpo(versao, 100));
            Por(perfil, "operating_system_build", TextoDoContrato.Limpo(Inteiro(windows, "UBR") is { } ubr ? $"{build}.{ubr}" : build, 100));
        }

        if (_fonte.Arquitetura is "x64" or "x86" or "arm64")
        {
            perfil["architecture"] = _fonte.Arquitetura;
        }

        string? processador = Texto(_fonte.Valores(VistaDoRegistro.Nativa, @"HARDWARE\DESCRIPTION\System\CentralProcessor\0"), "ProcessorNameString");
        Por(perfil, "cpu_model", TextoDoContrato.Limpo(processador is null ? null : Espacos().Replace(processador, " "), 200));
        perfil["logical_processors"] = Math.Max(1, _fonte.ProcessadoresLogicos);
        if (_fonte.MemoriaTotalMb is long memoria)
        {
            perfil["total_memory_mb"] = Math.Max(0, memoria);
        }

        var discos = new JsonArray();
        foreach (VolumeDoDisco volume in _fonte.Volumes().Take(MaximoDeVolumes))
        {
            if (TextoDoContrato.Limpo(volume.Nome, 64) is not { } nome)
            {
                continue;
            }

            var disco = new JsonObject { ["name"] = nome };
            Por(disco, "file_system", TextoDoContrato.Limpo(volume.SistemaDeArquivos, 32));
            disco["total_mb"] = Math.Max(0, volume.TotalMb);
            disco["free_mb"] = Math.Max(0, volume.LivreMb);
            discos.Add(disco);
        }

        perfil["disk_volumes"] = discos;

        // Só o Windows sem área de trabalho (Server Core, Nano) não tem como abrir sessão interativa.
        perfil["interactive_session_supported"] = Texto(windows, "InstallationType") is not ("Server Core" or "Nano Server");
    }

    /// <summary>O Uninstall do HKLM nas duas visões, sem componentes do sistema, atualizações e entradas sem nome.</summary>
    private JsonArray Programas()
    {
        var achados = new Dictionary<(string, string), (string Nome, string? Versao, string? Fabricante, string? Arquitetura)>();
        foreach ((VistaDoRegistro vista, string? arquitetura) in Vistas())
        {
            foreach (string subchave in _fonte.Subchaves(vista, Desinstalar))
            {
                IReadOnlyDictionary<string, object>? valores = _fonte.Valores(vista, $@"{Desinstalar}\{subchave}");
                if (valores is null || Inteiro(valores, "SystemComponent") == 1 || Texto(valores, "ParentKeyName") is not null
                    || Texto(valores, "ReleaseType") is { } tipo && EhAtualizacao(tipo))
                {
                    continue;
                }

                string? nome = TextoDoContrato.Limpo(SemCaminho(Texto(valores, "DisplayName")), 200);
                if (nome is null)
                {
                    continue;
                }

                string? versao = TextoDoContrato.Limpo(SemCaminho(Texto(valores, "DisplayVersion")), 64);
                var chave = (nome.ToUpperInvariant(), versao?.ToUpperInvariant() ?? "");
                achados.TryAdd(chave, (nome, versao, TextoDoContrato.Limpo(SemCaminho(Texto(valores, "Publisher")), 200), arquitetura));
            }
        }

        var programas = new JsonArray();
        foreach (var programa in achados.Values
                     .OrderBy(p => p.Nome, StringComparer.OrdinalIgnoreCase)
                     .ThenBy(p => p.Versao, StringComparer.OrdinalIgnoreCase)
                     .Take(MaximoDeProgramas))
        {
            var item = new JsonObject { ["nome"] = programa.Nome };
            Por(item, "versao", programa.Versao);
            Por(item, "fabricante", programa.Fabricante);
            Por(item, "arquitetura", programa.Arquitetura);
            programas.Add(item);
        }

        return programas;
    }

    /// <summary>
    /// O App Paths do HKLM nas duas visões: o nome (<c>excel.exe</c>) e a versão do arquivo. O caminho nunca sai, e o que
    /// está num perfil de usuário fica de fora. <paramref name="todos"/> recebe todos (os navegadores e o node saem daqui).
    /// </summary>
    private JsonArray Executaveis(Dictionary<string, string?> todos)
    {
        string? perfis = Texto(_fonte.Valores(VistaDoRegistro.Nativa, @"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"), "ProfilesDirectory");
        perfis = perfis is null ? null : Environment.ExpandEnvironmentVariables(perfis).TrimEnd('\\') + '\\';
        foreach ((VistaDoRegistro vista, _) in Vistas())
        {
            foreach (string nome in _fonte.Subchaves(vista, CaminhosDosProgramas))
            {
                if (nome.Length > 100 || !NomeDeExecutavel().IsMatch(nome) || todos.ContainsKey(nome))
                {
                    continue;
                }

                string? alvo = Alvo(Texto(_fonte.Valores(vista, $@"{CaminhosDosProgramas}\{nome}"), ""));
                if (alvo is null || EmPerfilDeUsuario(alvo, perfis) || !_fonte.ArquivoExiste(alvo))
                {
                    continue;
                }

                todos[nome] = TextoDoContrato.Limpo(_fonte.VersaoDoArquivo(alvo), 64);
            }
        }

        var executaveis = new JsonArray();
        foreach ((string nome, string? versao) in todos.OrderBy(e => e.Key, StringComparer.OrdinalIgnoreCase).Take(MaximoDeExecutaveis))
        {
            var item = new JsonObject { ["nome"] = nome };
            Por(item, "versao", versao);
            executaveis.Add(item);
        }

        return executaveis;
    }

    /// <summary>
    /// Os runtimes: os que o Portal Biason preparou (<c>runtimes\&lt;chave&gt;\&lt;versão&gt;\</c>, origem <c>portal</c>) e os
    /// do Windows (origem <c>maquina</c>): Python (PythonCore), .NET e .NET Desktop (pastas do <c>dotnet\shared</c>),
    /// Java (JavaSoft), Node.js, Windows PowerShell e PowerShell 7 (<c>pwsh</c>).
    /// </summary>
    private JsonArray Runtimes(IReadOnlyDictionary<string, string?> executaveis)
    {
        var achados = new List<(string Chave, string Versao, string Origem)>();
        void Achar(string chave, string? versao, string origem)
        {
            if (ChaveDeRuntime().IsMatch(chave) && TextoDoContrato.Limpo(versao, 64) is { } limpa)
            {
                achados.Add((chave, limpa, origem));
            }
        }

        string pastaDosRuntimes = Path.Combine(_dados, "runtimes");
        foreach (string chave in _fonte.Subpastas(pastaDosRuntimes).Where(Visivel))
        {
            foreach (string versao in _fonte.Subpastas(Path.Combine(pastaDosRuntimes, chave)).Where(Visivel))
            {
                Achar(chave, versao, "portal");
            }
        }

        foreach ((VistaDoRegistro vista, _) in Vistas())
        {
            const string PythonCore = @"SOFTWARE\Python\PythonCore";
            foreach (string marca in _fonte.Subchaves(vista, PythonCore))
            {
                Achar("python", Texto(_fonte.Valores(vista, $@"{PythonCore}\{marca}"), "Version") ?? marca.Split('-')[0], "maquina");
            }

            foreach (string familia in new[] { "Java Runtime Environment", "JRE", "Java Development Kit", "JDK" })
            {
                IReadOnlyList<string> versoes = _fonte.Subchaves(vista, $@"SOFTWARE\JavaSoft\{familia}");
                // "1.8" e "1.8.0_391": fica só a mais completa de cada família.
                foreach (string versao in versoes.Where(v => !versoes.Any(outra => outra.Length > v.Length && outra.StartsWith(v, StringComparison.Ordinal)
                                                                                     && outra[v.Length] is '.' or '_')))
                {
                    Achar("java", versao, "maquina");
                }
            }

            Achar("node", Texto(_fonte.Valores(vista, @"SOFTWARE\Node.js"), "Version"), "maquina");
            const string Pwsh = @"SOFTWARE\Microsoft\PowerShellCore\InstalledVersions";
            foreach (string instalacao in _fonte.Subchaves(vista, Pwsh))
            {
                Achar("pwsh", Texto(_fonte.Valores(vista, $@"{Pwsh}\{instalacao}"), "SemanticVersion"), "maquina");
            }
        }

        if (!achados.Any(r => r.Chave == "node") && executaveis.TryGetValue("node.exe", out string? node))
        {
            Achar("node", node, "maquina");
        }

        Achar("powershell", Texto(_fonte.Valores(VistaDoRegistro.Nativa, @"SOFTWARE\Microsoft\PowerShell\3\PowerShellEngine"), "PowerShellVersion"), "maquina");
        foreach (string programas in _fonte.PastasDeProgramas())
        {
            foreach ((string pasta, string chave) in new[] { ("Microsoft.NETCore.App", "dotnet"), ("Microsoft.WindowsDesktop.App", "dotnet-desktop") })
            {
                foreach (string versao in _fonte.Subpastas(Path.Combine(programas, "dotnet", "shared", pasta)).Where(v => v.Length > 0 && char.IsAsciiDigit(v[0])))
                {
                    Achar(chave, versao, "maquina");
                }
            }
        }

        var runtimes = new JsonArray();
        foreach ((string chave, string versao, string origem) in achados
                     .Distinct()
                     .OrderBy(r => r.Origem == "portal" ? 0 : 1)
                     .ThenBy(r => r.Chave, StringComparer.Ordinal)
                     .ThenBy(r => r.Versao, StringComparer.Ordinal)
                     .Take(MaximoDeRuntimes))
        {
            runtimes.Add(new JsonObject { ["chave"] = chave, ["versao"] = versao, ["origem"] = origem });
        }

        return runtimes;
    }

    private static JsonArray NavegadoresAchados(IReadOnlyDictionary<string, string?> executaveis)
    {
        var navegadores = new JsonArray();
        foreach ((string executavel, string chave) in Navegadores)
        {
            if (executaveis.TryGetValue(executavel, out string? versao) && versao is not null)
            {
                navegadores.Add(new JsonObject { ["chave"] = chave, ["versao"] = versao, ["origem"] = "maquina" });
            }
        }

        return navegadores;
    }

    private JsonArray DriversOdbc()
    {
        var drivers = new SortedSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach ((VistaDoRegistro vista, _) in Vistas())
        {
            foreach ((string nome, object valor) in _fonte.Valores(vista, @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers") ?? new Dictionary<string, object>())
            {
                if (valor is string instalado && instalado.Equals("Installed", StringComparison.OrdinalIgnoreCase)
                    && TextoDoContrato.Limpo(SemCaminho(nome), 200) is { } limpo)
                {
                    drivers.Add(limpo);
                }
            }
        }

        return new JsonArray(drivers.Take(MaximoDeDrivers).Select(d => (JsonNode?)JsonValue.Create(d)).ToArray());
    }

    /// <summary>Os serviços Win32 (sem drivers nem os serviços por usuário), com o início e, se der para ler, o estado.</summary>
    private JsonArray Servicos()
    {
        const string Servicos = @"SYSTEM\CurrentControlSet\Services";
        IReadOnlyDictionary<string, string>? estados = _fonte.EstadosDosServicos();
        var lista = new List<JsonObject>();
        foreach (string nome in _fonte.Subchaves(VistaDoRegistro.Nativa, Servicos).Order(StringComparer.OrdinalIgnoreCase))
        {
            IReadOnlyDictionary<string, object>? valores = _fonte.Valores(VistaDoRegistro.Nativa, $@"{Servicos}\{nome}");
            // SERVICE_WIN32_OWN_PROCESS (0x10) ou SHARE_PROCESS (0x20), e não SERVICE_USER_SERVICE (0x40).
            if (Inteiro(valores, "Type") is not { } tipo || (tipo & 0x30) == 0 || (tipo & 0x40) != 0 || nome.Length > 256)
            {
                continue;
            }

            var servico = new JsonObject { ["nome"] = nome };
            if (estados is not null && estados.TryGetValue(nome, out string? estado))
            {
                servico["estado"] = estado;
            }

            servico["inicio"] = Inteiro(valores, "Start") switch
            {
                2 => "automatico",
                3 => "manual",
                4 => "desativado",
                _ => "outro",
            };
            lista.Add(servico);
            if (lista.Count == MaximoDeServicos)
            {
                break;
            }
        }

        return new JsonArray(lista.ToArray<JsonNode>());
    }

    /// <summary>
    /// As versões em <c>automacoes\&lt;chave&gt;\&lt;versão&gt;\</c>. Pronta: o pacote conferido está lá (a pasta só entra
    /// depois de conferida) e, se a versão usa Python, o venv dela está montado (<c>ambientes\&lt;hash&gt;.pronto</c>).
    /// </summary>
    private JsonArray Automacoes()
    {
        string pasta = Path.Combine(_dados, "automacoes");
        string ambientes = Path.Combine(_dados, "ambientes");
        var automacoes = new JsonArray();
        foreach (string chave in _fonte.Subpastas(pasta).Where(c => c.Length <= 100 && ChaveDeAutomacao().IsMatch(c)).Order(StringComparer.Ordinal))
        {
            foreach (string versao in _fonte.Subpastas(Path.Combine(pasta, chave)).Where(VersaoSemVer.EhValida).Order(StringComparer.Ordinal))
            {
                string daVersao = Path.Combine(pasta, chave, versao);
                bool comPacote = _fonte.Subpastas(daVersao).Contains(PacotesDeAutomacao.PastaDoPacote, StringComparer.OrdinalIgnoreCase);
                string pacote = Path.Combine(daVersao, PacotesDeAutomacao.PastaDoPacote);
                bool pronta = comPacote;
                if (comPacote && _fonte.ArquivoExiste(Path.Combine(pacote, AmbientesPython.ArquivoDaVersao)))
                {
                    string venv = AmbientesPython.PastaDoAmbiente(ambientes, chave, versao);
                    pronta = _fonte.ArquivoExiste(venv + ".pronto") && _fonte.ArquivoExiste(Path.Combine(venv, "Scripts", "python.exe"));
                }

                automacoes.Add(new JsonObject { ["chave"] = chave, ["versao"] = versao, ["pronta"] = pronta });
                if (automacoes.Count == MaximoDeAutomacoes)
                {
                    return automacoes;
                }
            }
        }

        return automacoes;
    }

    /// <summary>A conta do serviço só sai com o nome se for uma conta do Windows; conta de pessoa vira "outra conta".</summary>
    internal static string NomeDaConta(ContaDoProcesso conta)
    {
        return conta.Sid switch
        {
            "S-1-5-18" => "SYSTEM",
            "S-1-5-19" => "LOCAL SERVICE",
            "S-1-5-20" => "NETWORK SERVICE",
            _ when conta.Sid.StartsWith("S-1-5-80-", StringComparison.Ordinal) =>
                conta.Nome is { } nome && nome.StartsWith(@"NT SERVICE\", StringComparison.OrdinalIgnoreCase) ? TextoDoContrato.Cortar(nome, 64) : "serviço do Windows",
            _ => "outra conta",
        };
    }

    /// <summary>
    /// A mensagem inteira cabe no limite: primeiro sai o fabricante dos programas (as regras não usam), depois o fim da
    /// maior lista, até caber.
    /// </summary>
    internal static void Caber(JsonObject perfil, int limite)
    {
        int tamanho = Tamanho(perfil);
        if (tamanho <= limite || perfil["inventario"] is not JsonObject inventario)
        {
            return;
        }

        if (inventario["programas"] is JsonArray programas)
        {
            foreach (JsonObject programa in programas.OfType<JsonObject>())
            {
                programa.Remove("fabricante");
            }

            tamanho = Tamanho(perfil);
        }

        string[] listas = ["servicos", "programas", "executaveis", "drivers_odbc", "automacoes", "runtimes", "navegadores"];
        while (tamanho > limite)
        {
            JsonArray? maior = null;
            int tamanhoDaMaior = 0;
            foreach (string nome in listas)
            {
                if (inventario[nome] is JsonArray lista && lista.Count > 0 && Tamanho(lista) is var t && t > tamanhoDaMaior)
                {
                    maior = lista;
                    tamanhoDaMaior = t;
                }
            }

            if (maior is null)
            {
                return;
            }

            double porItem = (double)tamanhoDaMaior / maior.Count;
            int tirar = Math.Clamp((int)Math.Ceiling((tamanho - limite) / porItem), 1, maior.Count);
            for (int i = 0; i < tirar; i++)
            {
                maior.RemoveAt(maior.Count - 1);
            }

            tamanho = Tamanho(perfil);
        }
    }

    private static int Tamanho(JsonNode no) => Encoding.UTF8.GetByteCount(no.ToJsonString());

    private IEnumerable<(VistaDoRegistro Vista, string? Arquitetura)> Vistas()
    {
        if (!_fonte.SistemaDe64Bits)
        {
            yield return (VistaDoRegistro.Nativa, "x86");
            yield break;
        }

        yield return (VistaDoRegistro.Bits64, _fonte.Arquitetura == "x64" ? "x64" : null);
        yield return (VistaDoRegistro.Bits32, "x86");
    }

    /// <summary>O executável do valor padrão do App Paths (com ou sem aspas, com variáveis do ambiente).</summary>
    private static string? Alvo(string? valor)
    {
        if (string.IsNullOrWhiteSpace(valor))
        {
            return null;
        }

        string texto = valor.Trim();
        if (texto.StartsWith('"'))
        {
            int fim = texto.IndexOf('"', 1);
            texto = fim > 1 ? texto[1..fim] : texto.Trim('"');
        }

        texto = Environment.ExpandEnvironmentVariables(texto).Trim();
        return texto.Length > 0 && Path.IsPathFullyQualified(texto) ? texto : null;
    }

    private static bool EmPerfilDeUsuario(string caminho, string? perfis)
    {
        return (perfis is not null && caminho.StartsWith(perfis, StringComparison.OrdinalIgnoreCase))
               || caminho.Contains(@"\Users\", StringComparison.OrdinalIgnoreCase)
               || caminho.Contains(@"\AppData\", StringComparison.OrdinalIgnoreCase);
    }

    /// <summary>Texto que parece caminho (<c>C:\...</c>, <c>\\servidor</c>) não sai.</summary>
    private static string? SemCaminho(string? texto)
    {
        return texto is null || texto.Contains(@":\", StringComparison.Ordinal) || texto.Contains(@"\\", StringComparison.Ordinal) ? null : texto;
    }

    private static bool EhAtualizacao(string tipo) =>
        tipo.Equals("Update", StringComparison.OrdinalIgnoreCase) || tipo.Equals("Hotfix", StringComparison.OrdinalIgnoreCase)
        || tipo.Equals("Security Update", StringComparison.OrdinalIgnoreCase) || tipo.Equals("Service Pack", StringComparison.OrdinalIgnoreCase);

    private static bool Visivel(string nome) => nome.Length > 0 && !nome.StartsWith('.');

    private static string? Texto(IReadOnlyDictionary<string, object>? valores, string nome)
    {
        if (valores is null || !valores.TryGetValue(nome, out object? valor))
        {
            return null;
        }

        string? texto = valor switch
        {
            string s => s,
            int i => i.ToString(CultureInfo.InvariantCulture),
            long l => l.ToString(CultureInfo.InvariantCulture),
            _ => null,
        };
        return string.IsNullOrWhiteSpace(texto) ? null : texto.Trim();
    }

    private static long? Inteiro(IReadOnlyDictionary<string, object>? valores, string nome)
    {
        if (valores is null || !valores.TryGetValue(nome, out object? valor))
        {
            return null;
        }

        return valor switch
        {
            int i => (uint)i, // REG_DWORD vem como int: 0xFFFFFFFF não vira -1
            long l => l,
            string s when long.TryParse(s, NumberStyles.Integer, CultureInfo.InvariantCulture, out long lido) => lido,
            _ => null,
        };
    }

    private static void Por(JsonObject objeto, string campo, string? valor)
    {
        if (valor is not null)
        {
            objeto[campo] = valor;
        }
    }

    [GeneratedRegex(@"\A[A-Za-z0-9]([A-Za-z0-9-]{0,62})(\.[A-Za-z0-9-]{1,63})*\z")]
    private static partial Regex FormatoDoHostname();

    [GeneratedRegex("\\A[^\\\\/:*?\"<>|]+\\z")]
    private static partial Regex NomeDeExecutavel();

    [GeneratedRegex(@"\A[a-z][a-z0-9._-]{0,63}\z")]
    private static partial Regex ChaveDeRuntime();

    [GeneratedRegex(@"\A[a-z][a-z0-9]*([._-][a-z0-9]+)*\z")]
    private static partial Regex ChaveDeAutomacao();

    [GeneratedRegex(@"\s+")]
    private static partial Regex Espacos();
}
