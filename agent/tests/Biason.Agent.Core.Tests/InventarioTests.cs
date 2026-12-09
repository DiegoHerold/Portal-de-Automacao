using System.Text;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Inventario;
using P = Biason.Agent.Core.Protocolo.Protocolo;
using V = Biason.Agent.Core.Inventario.VistaDoRegistro;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 3: o inventário (<c>agent.profile.updated</c>) sai com os campos do contrato, dentro dos limites (itens, textos e
/// os 256 KB da mensagem) e sem dados pessoais: nada de caminhos, nada do perfil de quem usa a máquina, nenhum nome de
/// pessoa. A fonte é falsa (sem registro de verdade), menos no teste que roda a fonte do Windows nesta máquina.
/// </summary>
public sealed class InventarioTests : IDisposable
{
    private const string Desinstalar = @"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall";
    private const string AppPaths = @"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths";
    private const string Servicos = @"SYSTEM\CurrentControlSet\Services";
    private const string Dados = @"C:\ProgramData\Portal Biason";

    private static readonly DateTimeOffset Agora = new(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);

    private readonly RelogioDeTeste _relogio = new(Agora);
    private readonly PastaTemporaria _pasta = new();

    public void Dispose() => _pasta.Dispose();

    [Fact]
    public void Inventario_tem_os_campos_do_contrato_sem_caminhos_nem_nomes_de_pessoas()
    {
        JsonObject perfil = Coletor(FonteComum()).Coletar();

        Assert.Equal("2026-11-30T12:00:00.000Z", perfil["observed_at"]!.GetValue<string>());
        Assert.True(perfil["revision"]!.GetValue<long>() >= 1);
        Assert.Equal("maq194.biason.local", perfil["hostname"]!.GetValue<string>());
        Assert.Equal("Windows 11 Pro 24H2", perfil["operating_system"]!.GetValue<string>());
        Assert.Equal("10.0.26100", perfil["operating_system_version"]!.GetValue<string>());
        Assert.Equal("26100.2314", perfil["operating_system_build"]!.GetValue<string>());
        Assert.Equal("x64", perfil["architecture"]!.GetValue<string>());
        Assert.Equal("Intel(R) Core(TM) i5-12400", perfil["cpu_model"]!.GetValue<string>());
        Assert.Equal(12, perfil["logical_processors"]!.GetValue<int>());
        Assert.Equal(16384, perfil["total_memory_mb"]!.GetValue<long>());
        Assert.Equal("""[{"name":"C:","file_system":"NTFS","total_mb":488000,"free_mb":120000}]""", perfil["disk_volumes"]!.ToJsonString());
        Assert.True(perfil["interactive_session_supported"]!.GetValue<bool>());

        JsonObject inventario = perfil["inventario"]!.AsObject();
        var programas = inventario["programas"]!.AsArray().Select(p => p!.AsObject()).ToList();
        Assert.Equal(
            ["Microsoft 365 Apps for business - pt-br", "Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.40.33810", new string('x', 200)],
            programas.Select(p => p["nome"]!.GetValue<string>()));
        Assert.Equal("""{"nome":"Microsoft 365 Apps for business - pt-br","versao":"16.0.18129.20158","fabricante":"Microsoft Corporation","arquitetura":"x64"}""",
            programas[0].ToJsonString());
        Assert.Equal("x86", programas[1]["arquitetura"]!.GetValue<string>());

        Assert.Equal(
            """[{"nome":"chrome.exe","versao":"131.0.6778.86"},{"nome":"excel.exe","versao":"16.0.18129.20158"},{"nome":"msedge.exe","versao":"131.0.2903.70"},{"nome":"node.exe","versao":"20.11.0.0"}]""",
            inventario["executaveis"]!.ToJsonString());
        Assert.Equal(
            """[{"chave":"chrome","versao":"131.0.6778.86","origem":"maquina"},{"chave":"edge","versao":"131.0.2903.70","origem":"maquina"}]""",
            inventario["navegadores"]!.ToJsonString());

        var runtimes = inventario["runtimes"]!.AsArray()
            .Select(r => $"{r!["chave"]!.GetValue<string>()} {r["versao"]!.GetValue<string>()} {r["origem"]!.GetValue<string>()}").ToList();
        Assert.Equal(
            [
                "python 3.12.10 portal",
                "dotnet 10.0.0 maquina", "dotnet 8.0.11 maquina", "dotnet-desktop 10.0.0 maquina", "java 1.8.0_391 maquina",
                "node 20.11.0.0 maquina", "powershell 5.1.26100.2161 maquina", "pwsh 7.4.6 maquina", "python 3.12.4 maquina",
            ],
            runtimes);

        Assert.Equal("""["Microsoft Access Driver (*.mdb)","PostgreSQL Unicode(x64)","SQL Server"]""", inventario["drivers_odbc"]!.ToJsonString());
        Assert.Equal(
            """[{"nome":"Desativado","inicio":"desativado"},{"nome":"PortalBiason","estado":"executando","inicio":"automatico"},{"nome":"Spooler","estado":"executando","inicio":"automatico"},{"nome":"wuauserv","estado":"parado","inicio":"manual"}]""",
            inventario["servicos"]!.ToJsonString());
        Assert.Equal(
            """[{"chave":"conferencia-fiscal","versao":"1.1.0","pronta":true},{"chave":"integracao","versao":"2.0.0","pronta":true},{"chave":"integracao","versao":"2.1.0","pronta":false},{"chave":"quebrada","versao":"1.0.0","pronta":false}]""",
            inventario["automacoes"]!.ToJsonString());
        Assert.Equal("outra conta", inventario["conta_do_servico"]!.GetValue<string>());
        Assert.False(inventario["servico_e_administrador"]!.GetValue<bool>());
        Assert.Equal("""{"gravavel":true,"livre_mb":120000}""", inventario["pasta_de_dados"]!.ToJsonString());

        // Nada de caminho (nenhuma barra invertida), do perfil ou do nome de quem usa a máquina.
        string json = perfil.ToJsonString();
        Assert.DoesNotContain("\\\\", json, StringComparison.Ordinal);
        Assert.DoesNotContain("diego", json, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("Users", json, StringComparison.OrdinalIgnoreCase);
        Assert.DoesNotContain("pessoal", json, StringComparison.OrdinalIgnoreCase);
    }

    [Theory]
    [InlineData("S-1-5-19", @"NT AUTHORITY\LOCAL SERVICE", "LOCAL SERVICE")]
    [InlineData("S-1-5-18", @"NT AUTHORITY\SYSTEM", "SYSTEM")]
    [InlineData("S-1-5-20", @"NT AUTHORITY\NETWORK SERVICE", "NETWORK SERVICE")]
    [InlineData("S-1-5-80-1-2-3-4-5", @"NT SERVICE\PortalBiason", @"NT SERVICE\PortalBiason")]
    [InlineData("S-1-5-80-1-2-3-4-5", @"MAQUINA\outro", "serviço do Windows")]
    [InlineData("S-1-5-21-1-2-3-1001", @"MAQUINA\diego", "outra conta")]
    public void Conta_do_servico_so_sai_com_nome_se_for_do_Windows(string sid, string nome, string esperado)
    {
        Assert.Equal(esperado, ColetorDoInventario.NomeDaConta(new ContaDoProcesso(sid, nome)));
    }

    [Fact]
    public void Server_core_nao_tem_sessao_interativa_e_hostname_fora_do_formato_e_limpo()
    {
        FonteDeTeste fonte = FonteComum();
        fonte.Chave(V.Nativa, @"SOFTWARE\Microsoft\Windows NT\CurrentVersion", ("ProductName", "Windows Server 2022 Datacenter"), ("CurrentBuild", "20348"),
            ("InstallationType", "Server Core"));
        JsonObject perfil = new ColetorDoInventario(fonte, Dados, "MAQUINA_DA_SALA", _relogio).Coletar();
        Assert.False(perfil["interactive_session_supported"]!.GetValue<bool>());
        Assert.Equal("Windows Server 2022 Datacenter", perfil["operating_system"]!.GetValue<string>());
        Assert.Equal("maquina-da-sala", perfil["hostname"]!.GetValue<string>());
    }

    [Fact]
    public void Listas_e_textos_respeitam_os_limites_e_a_mensagem_cabe_em_256_KB()
    {
        FonteDeTeste fonte = FonteComum();
        for (int i = 0; i < 900; i++)
        {
            fonte.Chave(V.Bits64, $@"{Desinstalar}\P{i:000}", ("DisplayName", $"Programa {i:000} " + new string('n', 300)),
                ("DisplayVersion", $"{i}." + new string('9', 100)), ("Publisher", new string('f', 300)));
        }

        for (int i = 0; i < 400; i++)
        {
            string alvo = $@"C:\Program Files\P{i}\app{i}.exe";
            fonte.Chave(V.Bits64, $@"{AppPaths}\app{i:000}.exe", ("", alvo));
            fonte.Arquivo(alvo, $"1.0.{i}.0");
        }

        for (int i = 0; i < 700; i++)
        {
            fonte.Chave(V.Nativa, $@"{Servicos}\S{i:000}{new string('s', 240)}", ("Type", 0x10), ("Start", 3));
        }

        var drivers = Enumerable.Range(0, 150).Select(i => ($"Driver {i:000} " + new string('d', 300), (object)"Installed")).ToArray();
        fonte.Chave(V.Bits64, @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers", drivers);

        JsonObject perfil = Coletor(fonte).Coletar();

        JsonObject inventario = perfil["inventario"]!.AsObject();
        int tamanho = Encoding.UTF8.GetByteCount(P.Envelope("agent.profile.updated", perfil, P.NovoMessageId(), "2026-11-30T12:00:00.000Z",
            "agt_9f2Kq7LmP3xV8nR4tY6wZ1cB", P.NovaInstancia()).ToJsonString());
        Assert.True(tamanho <= P.MaximoDe("agent.profile.updated"), $"{tamanho} bytes");
        Assert.True(Encoding.UTF8.GetByteCount(perfil.ToJsonString()) <= ColetorDoInventario.LimiteDoPayload);

        JsonArray programas = inventario["programas"]!.AsArray();
        Assert.InRange(programas.Count, 1, 800);
        Assert.All(programas, p =>
        {
            Assert.InRange(p!["nome"]!.GetValue<string>().Length, 1, 200);
            Assert.InRange(p["versao"]!.GetValue<string>().Length, 1, 64);
            Assert.Null(p["fabricante"]); // o primeiro a sair quando não cabe
        });
        JsonArray executaveis = inventario["executaveis"]!.AsArray();
        Assert.InRange(executaveis.Count, 1, 300);
        Assert.All(executaveis, e => Assert.Matches(@"\A[^\\/:*?""<>|]{1,100}\z", e!["nome"]!.GetValue<string>()));
        JsonArray servicos = inventario["servicos"]!.AsArray();
        Assert.InRange(servicos.Count, 1, 600);
        Assert.All(servicos, s => Assert.InRange(s!["nome"]!.GetValue<string>().Length, 1, 256));
        JsonArray odbc = inventario["drivers_odbc"]!.AsArray();
        Assert.InRange(odbc.Count, 1, 100);
        Assert.All(odbc, d => Assert.InRange(d!.GetValue<string>().Length, 1, 200));
        Assert.InRange(inventario["runtimes"]!.AsArray().Count, 1, 60);
    }

    [Fact]
    public void Sem_corte_cada_lista_para_no_maximo_do_contrato()
    {
        FonteDeTeste fonte = FonteComum();
        for (int i = 0; i < 900; i++)
        {
            fonte.Chave(V.Bits32, $@"{Desinstalar}\P{i:000}", ("DisplayName", $"P{i:000}"));
        }

        for (int i = 0; i < 700; i++)
        {
            fonte.Chave(V.Nativa, $@"{Servicos}\S{i:000}", ("Type", 0x20), ("Start", 2));
        }

        JsonObject inventario = Coletor(fonte).Coletar()["inventario"]!.AsObject();
        Assert.Equal(ColetorDoInventario.MaximoDeProgramas, inventario["programas"]!.AsArray().Count);
        Assert.Equal(ColetorDoInventario.MaximoDeServicos, inventario["servicos"]!.AsArray().Count);
        Assert.NotNull(inventario["programas"]![0]!["fabricante"]); // coube: nada tirado
    }

    [Fact]
    public void Recente_reaproveita_o_inventario_por_ate_5_minutos()
    {
        var fonte = FonteComum();
        ColetorDoInventario coletor = Coletor(fonte);
        JsonObject primeiro = coletor.Coletar();
        fonte.Chave(V.Bits64, $@"{AppPaths}\winword.exe", ("", @"C:\Program Files\Office\WINWORD.EXE"));
        fonte.Arquivo(@"C:\Program Files\Office\WINWORD.EXE", "16.0.1.0");

        _relogio.Avancar(TimeSpan.FromMinutes(4));
        Assert.True(JsonNode.DeepEquals(primeiro, coletor.Recente(ColetorDoInventario.IdadeParaConferir)));

        _relogio.Avancar(TimeSpan.FromMinutes(2));
        JsonObject novo = coletor.Recente(ColetorDoInventario.IdadeParaConferir);
        Assert.Contains(novo["inventario"]!["executaveis"]!.AsArray(), e => e!["nome"]!.GetValue<string>() == "winword.exe");
    }

    [Fact]
    public void Fonte_do_windows_nesta_maquina_monta_um_inventario_valido()
    {
        var coletor = new ColetorDoInventario(new FonteDoWindows(), _pasta.Caminho, "maquina-de-teste", TimeProvider.System);
        JsonObject perfil = coletor.Coletar();

        // Só com BIASON_INVENTARIO_SAIDA=<arquivo>: grava o payload montado nesta máquina, para conferir com o validador
        // do Portal. Sem a variável, não grava nada.
        if (Environment.GetEnvironmentVariable("BIASON_INVENTARIO_SAIDA") is { Length: > 0 } saida)
        {
            File.WriteAllText(saida, perfil.ToJsonString(), new UTF8Encoding(encoderShouldEmitUTF8Identifier: false));
        }

        Assert.Equal("maquina-de-teste", perfil["hostname"]!.GetValue<string>());
        Assert.Contains(perfil["architecture"]!.GetValue<string>(), new[] { "x64", "x86", "arm64" });
        Assert.True(perfil["logical_processors"]!.GetValue<int>() >= 1);
        Assert.True(perfil["total_memory_mb"]!.GetValue<long>() > 0);
        Assert.NotEmpty(perfil["disk_volumes"]!.AsArray());
        JsonObject inventario = perfil["inventario"]!.AsObject();
        Assert.Contains(inventario["servicos"]!.AsArray(), s => s!["estado"]?.GetValue<string>() == "executando");
        Assert.Contains(inventario["runtimes"]!.AsArray(), r => r!["chave"]!.GetValue<string>() == "powershell");
        Assert.True(inventario["pasta_de_dados"]!["gravavel"]!.GetValue<bool>());
        Assert.Contains(inventario["conta_do_servico"]!.GetValue<string>(), new[] { "outra conta", "SYSTEM", "LOCAL SERVICE", "NETWORK SERVICE" });
        Assert.True(Encoding.UTF8.GetByteCount(perfil.ToJsonString()) <= ColetorDoInventario.LimiteDoPayload);

        // Nenhum caminho do perfil de quem roda os testes vai junto.
        string perfilDoUsuario = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        Assert.DoesNotContain(new JsonArray(perfilDoUsuario).ToJsonString()[2..^2], perfil.ToJsonString(), StringComparison.OrdinalIgnoreCase);
        Assert.All(inventario["executaveis"]!.AsArray(), e => Assert.Matches(@"\A[^\\/:*?""<>|]{1,100}\z", e!["nome"]!.GetValue<string>()));
    }

    private ColetorDoInventario Coletor(FonteDeTeste fonte) => new(fonte, Dados, "maq194.biason.local", _relogio);

    private static FonteDeTeste FonteComum()
    {
        var fonte = new FonteDeTeste();
        fonte.Chave(V.Nativa, @"SOFTWARE\Microsoft\Windows NT\CurrentVersion", ("ProductName", "Windows 10 Pro"), ("DisplayVersion", "24H2"),
            ("CurrentBuild", "26100"), ("UBR", 2314), ("CurrentMajorVersionNumber", 10), ("CurrentMinorVersionNumber", 0), ("InstallationType", "Client"));
        fonte.Chave(V.Nativa, @"HARDWARE\DESCRIPTION\System\CentralProcessor\0", ("ProcessorNameString", "Intel(R) Core(TM)   i5-12400   "));
        fonte.Chave(V.Nativa, @"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList", ("ProfilesDirectory", @"C:\Users"));

        // Programas: o comum, o mesmo na outra visão, os que não entram e um nome longo demais.
        fonte.Chave(V.Bits64, $@"{Desinstalar}\{{90160000-0011}}", ("DisplayName", "Microsoft 365 Apps for business - pt-br"),
            ("DisplayVersion", "16.0.18129.20158"), ("Publisher", "Microsoft Corporation"));
        fonte.Chave(V.Bits32, $@"{Desinstalar}\Office32", ("DisplayName", "Microsoft 365 Apps for business - pt-br"), ("DisplayVersion", "16.0.18129.20158"));
        fonte.Chave(V.Bits32, $@"{Desinstalar}\VC", ("DisplayName", "Microsoft Visual C++ 2015-2022 Redistributable (x64) - 14.40.33810"),
            ("DisplayVersion", "14.40.33810.0"), ("Publisher", "Microsoft Corporation"));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\KB5001", ("DisplayName", "Atualização do Office (KB5001)"), ("ParentKeyName", "Office"));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\Componente", ("DisplayName", "Componente do sistema"), ("SystemComponent", 1));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\Hotfix", ("DisplayName", "Hotfix qualquer"), ("ReleaseType", "Hotfix"));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\SemNome", ("DisplayVersion", "1.0"));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\Caminho", ("DisplayName", @"C:\Users\diego\AppData\Local\pessoal\app.exe"));
        fonte.Chave(V.Bits64, $@"{Desinstalar}\Longo", ("DisplayName", new string('x', 300)));

        // App Paths: o caminho nunca sai; o que está no perfil de alguém e o que sumiu ficam de fora.
        Executavel(fonte, V.Bits64, "excel.exe", @"C:\Program Files\Microsoft Office\root\Office16\EXCEL.EXE", "16.0.18129.20158");
        Executavel(fonte, V.Bits64, "chrome.exe", @"""C:\Program Files\Google\Chrome\Application\chrome.exe""", "131.0.6778.86");
        Executavel(fonte, V.Bits32, "msedge.exe", @"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", "131.0.2903.70");
        Executavel(fonte, V.Bits64, "node.exe", @"C:\Program Files\nodejs\node.exe", "20.11.0.0");
        Executavel(fonte, V.Bits32, "pessoal.exe", @"C:\Users\diego\AppData\Local\Pessoal\pessoal.exe", "1.0.0.0");
        fonte.Chave(V.Bits64, $@"{AppPaths}\sumiu.exe", ("", @"C:\Program Files\Sumiu\sumiu.exe"));

        fonte.Chave(V.Bits64, @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers", ("SQL Server", "Installed"), ("PostgreSQL Unicode(x64)", "Installed"));
        fonte.Chave(V.Bits32, @"SOFTWARE\ODBC\ODBCINST.INI\ODBC Drivers", ("SQL Server", "Installed"), ("Microsoft Access Driver (*.mdb)", "Installed"),
            ("Removido", "Removed"));

        // Serviços: Win32 entram; driver e serviço por usuário, não.
        fonte.Chave(V.Nativa, $@"{Servicos}\Spooler", ("Type", 0x10), ("Start", 2));
        fonte.Chave(V.Nativa, $@"{Servicos}\PortalBiason", ("Type", 0x10), ("Start", 2));
        fonte.Chave(V.Nativa, $@"{Servicos}\wuauserv", ("Type", 0x20), ("Start", 3));
        fonte.Chave(V.Nativa, $@"{Servicos}\Desativado", ("Type", 0x10), ("Start", 4));
        fonte.Chave(V.Nativa, $@"{Servicos}\Tcpip", ("Type", 0x1), ("Start", 1));
        fonte.Chave(V.Nativa, $@"{Servicos}\CDPUserSvc", ("Type", 0x60), ("Start", 2));
        fonte.Estados["Spooler"] = "executando";
        fonte.Estados["PortalBiason"] = "executando";
        fonte.Estados["wuauserv"] = "parado";

        // Runtimes da máquina e o Python que o Portal Biason preparou.
        fonte.Chave(V.Bits64, @"SOFTWARE\Python\PythonCore\3.12", ("Version", "3.12.4"));
        fonte.Chave(V.Bits64, @"SOFTWARE\JavaSoft\Java Runtime Environment\1.8", ("CurrentVersion", "1.8.0_391"));
        fonte.Chave(V.Bits64, @"SOFTWARE\JavaSoft\Java Runtime Environment\1.8.0_391", ("JavaHome", @"C:\Program Files\Java\jre1.8.0_391"));
        fonte.Chave(V.Nativa, @"SOFTWARE\Microsoft\PowerShell\3\PowerShellEngine", ("PowerShellVersion", "5.1.26100.2161"));
        fonte.Chave(V.Bits64, @"SOFTWARE\Microsoft\PowerShellCore\InstalledVersions\{31ab5147}", ("SemanticVersion", "7.4.6"));
        fonte.Pasta(@"C:\Programas\dotnet\shared\Microsoft.NETCore.App\8.0.11");
        fonte.Pasta(@"C:\Programas\dotnet\shared\Microsoft.NETCore.App\10.0.0");
        fonte.Pasta(@"C:\Programas\dotnet\shared\Microsoft.WindowsDesktop.App\10.0.0");
        fonte.Pasta($@"{Dados}\runtimes\python\3.12.10");
        fonte.Pasta($@"{Dados}\runtimes\python\.3.13.0.parcial");

        // Automações preparadas: sem Python (pronta), com o venv pronto, sem o venv e sem o pacote.
        fonte.Pasta($@"{Dados}\automacoes\conferencia-fiscal\1.1.0\pacote");
        fonte.Pasta($@"{Dados}\automacoes\integracao\2.0.0\pacote");
        fonte.Arquivo($@"{Dados}\automacoes\integracao\2.0.0\pacote\.python-version", null);
        string venv = AmbientesPython.PastaDoAmbiente($@"{Dados}\ambientes", "integracao", "2.0.0");
        fonte.Arquivo(venv + ".pronto", null);
        fonte.Arquivo($@"{venv}\Scripts\python.exe", null);
        fonte.Pasta($@"{Dados}\automacoes\integracao\2.1.0\pacote");
        fonte.Arquivo($@"{Dados}\automacoes\integracao\2.1.0\pacote\.python-version", null);
        fonte.Pasta($@"{Dados}\automacoes\integracao\.2.2.0.parcial\pacote");
        fonte.Pasta($@"{Dados}\automacoes\quebrada\1.0.0");
        fonte.Pasta($@"{Dados}\automacoes\Fora Do Formato\1.0.0\pacote");
        return fonte;
    }

    private static void Executavel(FonteDeTeste fonte, V vista, string nome, string alvo, string versao)
    {
        fonte.Chave(vista, $@"{AppPaths}\{nome}", ("", alvo));
        fonte.Arquivo(alvo.Trim('"'), versao);
    }

    /// <summary>Registro, pastas e arquivos de mentira: o que o teste montou, nada da máquina.</summary>
    private sealed class FonteDeTeste : IFonteDoInventario
    {
        private readonly Dictionary<string, Dictionary<string, object>> _valores = new(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, List<string>> _subchaves = new(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, List<string>> _subpastas = new(StringComparer.OrdinalIgnoreCase);
        private readonly Dictionary<string, string?> _arquivos = new(StringComparer.OrdinalIgnoreCase);

        public Dictionary<string, string> Estados { get; } = new(StringComparer.OrdinalIgnoreCase);

        public bool SistemaDe64Bits => true;

        public string? Arquitetura => "x64";

        public int ProcessadoresLogicos => 12;

        public long? MemoriaTotalMb => 16384;

        public void Chave(V vista, string caminho, params (string Nome, object Valor)[] valores)
        {
            string prefixo = Visao(vista);
            _valores[$"{prefixo}|{caminho}"] = valores.ToDictionary(v => v.Nome, v => v.Valor, StringComparer.OrdinalIgnoreCase);
            Registrar(_subchaves, prefixo, caminho);
        }

        public void Pasta(string caminho) => Registrar(_subpastas, "", caminho);

        public void Arquivo(string caminho, string? versao) => _arquivos[caminho] = versao;

        public IReadOnlyList<string> Subchaves(V vista, string caminho) =>
            _subchaves.TryGetValue($"{Visao(vista)}|{caminho}", out List<string>? filhas) ? filhas : [];

        public IReadOnlyDictionary<string, object>? Valores(V vista, string caminho) =>
            _valores.TryGetValue($"{Visao(vista)}|{caminho}", out Dictionary<string, object>? valores) ? valores : null;

        public IReadOnlyList<VolumeDoDisco> Volumes() => [new VolumeDoDisco("C:", "NTFS", 488000, 120000)];

        public IReadOnlyList<string> PastasDeProgramas() => [@"C:\Programas"];

        public IReadOnlyList<string> Subpastas(string pasta) => _subpastas.TryGetValue($"|{pasta}", out List<string>? filhas) ? filhas : [];

        public bool ArquivoExiste(string caminho) => _arquivos.ContainsKey(caminho);

        public string? VersaoDoArquivo(string caminho) => _arquivos.GetValueOrDefault(caminho);

        public IReadOnlyDictionary<string, string>? EstadosDosServicos() => Estados;

        public ContaDoProcesso Conta() => new("S-1-5-21-1-2-3-1001", @"MAQUINA\diego");

        public bool ContaEAdministradora() => false;

        public long? LivreMb(string pasta) => 120000;

        public bool Gravavel(string pasta) => true;

        // No Windows de 64 bits, a visão do processo (64 bits) é a de 64.
        private static string Visao(V vista) => vista == V.Bits32 ? "32" : "64";

        private static void Registrar(Dictionary<string, List<string>> filhas, string prefixo, string caminho)
        {
            string atual = caminho;
            while (atual.LastIndexOf('\\') is var corte and > 0)
            {
                string mae = atual[..corte];
                string nome = atual[(corte + 1)..];
                if (!filhas.TryGetValue($"{prefixo}|{mae}", out List<string>? lista))
                {
                    lista = [];
                    filhas[$"{prefixo}|{mae}"] = lista;
                }

                if (!lista.Contains(nome, StringComparer.OrdinalIgnoreCase))
                {
                    lista.Add(nome);
                }

                atual = mae;
            }
        }
    }
}
