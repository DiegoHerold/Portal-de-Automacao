using System.Security.Principal;
using System.Text.Json.Nodes;
using Biason.Agent.Bandeja;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 5b, o Rodar das pastas locais: o Agent só aceita a oferta local que a pessoa confirmou na janela (o Portal sozinho
/// não faz rodar código sem assinatura); a confirmação vale uma vez; a janela roda o comando que a pessoa viu, com as
/// variáveis do canal, e devolve o fim; parar derruba a árvore.
/// </summary>
public sealed class RodarPastaLocalTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;
    private readonly string _eu;

    public RodarPastaLocalTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", TimeProvider.System, noConsole: false, noWindows: false);
        using WindowsIdentity identidade = WindowsIdentity.GetCurrent();
        _eu = identidade.User!.Value;
    }

    public void Dispose()
    {
        _registro.Dispose();
        _pasta.Dispose();
    }

    [Fact]
    public void Oferta_local_so_entra_com_a_confirmacao_da_janela()
    {
        var host = new LancadorDeTeste(new ContaDeExecucao(_eu, Interativa: true));
        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(Gerente(host, janela: null).Ofertar(OfertaLocal("att_1", "7"))));

        var fechada = new JanelaDeTeste(conta: null);
        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(Gerente(host, fechada).Ofertar(OfertaLocal("att_2", "7"))));

        var janela = new JanelaDeTeste(new ContaDeExecucao(_eu, Interativa: true));
        GerenteDeExecucoes gerente = Gerente(host, janela);
        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(gerente.Ofertar(OfertaLocal("att_3", "7"))));
        janela.Confirmadas.Add("8"); // confirmou outra pasta: não vale para esta
        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(gerente.Ofertar(OfertaLocal("att_4", "7"))));
        janela.Confirmadas.Add("7");
        Assert.Equal("execution.accepted", gerente.Ofertar(OfertaLocal("att_5", "7"))!.Value.Tipo);
        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(gerente.Ofertar(OfertaLocal("att_6", "7")))); // gasta uma vez

        // A oferta comum (assinada) segue pelo host de sessão, sem confirmação.
        Assert.Equal("execution.accepted", gerente.Ofertar(Oferta("att_7", local: false))!.Value.Tipo);
    }

    [Fact]
    public void Pasta_assinada_entra_sem_confirmacao_mas_so_com_a_janela_aberta()
    {
        var host = new LancadorDeTeste(new ContaDeExecucao(_eu, Interativa: true));
        JsonObject Assinada(string tentativa)
        {
            JsonObject oferta = OfertaLocal(tentativa, "7");
            oferta["automation"]!["pasta_assinada"] = true;
            return oferta;
        }

        Assert.Equal("LOCAL_NOT_CONFIRMED", Codigo(Gerente(host, new JanelaDeTeste(conta: null)).Ofertar(Assinada("att_1"))));
        var janela = new JanelaDeTeste(new ContaDeExecucao(_eu, Interativa: true));
        GerenteDeExecucoes gerente = Gerente(host, janela);
        Assert.Equal("execution.accepted", gerente.Ofertar(Assinada("att_2"))!.Value.Tipo);
        Assert.Equal("execution.accepted", gerente.Ofertar(Assinada("att_3"))!.Value.Tipo); // não gasta confirmação nenhuma
        // "pasta_assinada" sem "local" não vale nada: oferta comum.
        JsonObject soAssinada = Oferta("att_4", local: false);
        soAssinada["automation"]!["pasta_assinada"] = true;
        Assert.False(GerenteDeExecucoes.EhPastaAssinada(soAssinada));
    }

    [Fact]
    public async Task A_janela_confirma_lanca_o_que_foi_confirmado_e_devolve_o_fim()
    {
        string nome = $"PortalBiason.Janela.Teste.{Guid.NewGuid():N}";
        await using var servidor = new ServidorDaJanela(nome, [new SecurityIdentifier(_eu)], null, _registro, TimeProvider.System);
        await servidor.IniciarAsync(CancellationToken.None);
        using var rodadas = new RodadasLocais();
        using var conexao = new ConexaoComONucleo(rodadas, nome);
        await Esperar(() => servidor.Conta is not null);
        Assert.Equal(_eu, servidor.Conta!.Sid);

        // Confirmar: vale uma vez.
        await conexao.ConfirmarAsync("42");
        Assert.True(servidor.UsarConfirmacao("42"));
        Assert.False(servidor.UsarConfirmacao("42"));

        // Sem o Rodar confirmado na janela, nada é lançado.
        await Assert.ThrowsAsync<FalhaAoLancar>(() => servidor.LancarAsync(Pedido("att_a", "42"), _ => { }, CancellationToken.None));

        // Com o comando confirmado: roda com as variáveis do canal e devolve o código de saída.
        string cmd = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.System), "cmd.exe");
        rodadas.Guardar("42", new RodadasLocais.ComandoLocal(_pasta.Caminho, cmd, ["/c", "echo ok-%PB_TESTE%& exit /b 3"], "cmd"));
        var linhas = new List<string>();
        IProcessoLancado processo = await servidor.LancarAsync(Pedido("att_b", "42"), l => { lock (linhas) { linhas.Add(l.Texto); } }, CancellationToken.None);
        Assert.True(processo.Pid > 0);
        Termino fim = await processo.Terminou.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(3, fim.CodigoDeSaida);
        Assert.Equal(MotivoDoTermino.Normal, fim.Motivo);
        lock (linhas)
        {
            Assert.Contains("ok-valor", linhas);
        }

        // Parar derruba a árvore.
        rodadas.Guardar("42", new RodadasLocais.ComandoLocal(_pasta.Caminho, cmd, ["/c", "ping -n 60 127.0.0.1 >nul"], "cmd"));
        IProcessoLancado longo = await servidor.LancarAsync(Pedido("att_c", "42"), _ => { }, CancellationToken.None);
        await longo.PararAsync();
        Termino parado = await longo.Terminou.WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(MotivoDoTermino.Parado, parado.Motivo);
        Assert.Equal(0, rodadas.Rodando);
    }

    [Fact]
    public async Task No_terminal_o_console_roda_o_comando_na_pasta_e_devolve_o_codigo_dele()
    {
        string script = Path.Combine(_pasta.Caminho, "fake python.cmd");
        File.WriteAllText(script, "@echo argumento=%~1& echo pasta=%CD%& exit /b 5\r\n");
        var comando = new RodadasLocais.ComandoLocal(_pasta.Caminho, script, ["com espaço", "-m"], ".venv\\Scripts\\python -m eco", Terminal: true);
        System.Diagnostics.ProcessStartInfo inicio = RodadasLocais.NoTerminal(comando);
        Assert.EndsWith("cmd.exe", inicio.FileName, StringComparison.OrdinalIgnoreCase);
        Assert.False(inicio.RedirectStandardOutput); // no terminal, a saída aparece no console

        // Aqui sem console: a tecla do "pause" vem pela entrada.
        inicio.CreateNoWindow = true;
        inicio.RedirectStandardInput = true;
        inicio.RedirectStandardOutput = true;
        using var processo = System.Diagnostics.Process.Start(inicio)!;
        await processo.StandardInput.WriteLineAsync();
        processo.StandardInput.Close();
        string saida = await processo.StandardOutput.ReadToEndAsync();
        await processo.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(20));
        Assert.Equal(5, processo.ExitCode);
        Assert.Contains("argumento=com espaço", saida, StringComparison.Ordinal);
        Assert.Contains($"pasta={_pasta.Caminho}", saida, StringComparison.OrdinalIgnoreCase);
        Assert.Contains("codigo 5", saida, StringComparison.Ordinal);
    }

    [Fact]
    public void O_comando_vem_do_entrypoint_e_so_python_roda()
    {
        string pasta = Path.Combine(_pasta.Caminho, "dev");
        Directory.CreateDirectory(Path.Combine(pasta, ".venv", "Scripts"));
        File.WriteAllText(Path.Combine(pasta, ".venv", "Scripts", "python.exe"), "");
        File.WriteAllText(Path.Combine(pasta, "automation.yaml"),
            "id: biason.eco # comentário\nentrypoint:\n  type: \"python-module\"\n  module: eco.principal  # o módulo\nexecution:\n  mode: tela\n");
        RodadasLocais.ComandoLocal comando = RodadasLocais.Montar(pasta);
        Assert.Equal(Path.Combine(pasta, ".venv", "Scripts", "python.exe"), comando.Executavel);
        Assert.Equal(["-X", "utf8", "-m", "eco.principal"], comando.Argumentos);
        Assert.Equal(@".venv\Scripts\python -m eco.principal", comando.Descricao);

        File.WriteAllText(Path.Combine(pasta, "automation.yaml"), "entrypoint: {type: python-function, module: app, function: main}\n");
        Assert.Equal(["-X", "utf8", "-c", RodadasLocais.ChamarFuncao, "app", "main"], RodadasLocais.Montar(pasta).Argumentos);

        foreach (string yaml in new[] { "entrypoint:\n  type: powershell-script\n  path: x.ps1\n", "entrypoint:\n  type: python-module\n  module: \"os; import x\"\n", "id: sem.entrada\n" })
        {
            File.WriteAllText(Path.Combine(pasta, "automation.yaml"), yaml);
            Assert.Throws<InvalidOperationException>(() => RodadasLocais.Montar(pasta));
        }
    }

    private PedidoDeLancamento Pedido(string id, string automacao) => new(
        id, "", [], _pasta.Caminho, new Dictionary<string, string> { ["PB_TESTE"] = "valor" }, 256, 8, 60, CapturarSaida: true, Janela: false, PastaLocal: automacao);

    private static async Task Esperar(Func<bool> condicao)
    {
        for (int i = 0; i < 200 && !condicao(); i++)
        {
            await Task.Delay(50);
        }

        Assert.True(condicao(), "a janela não conectou no pipe");
    }

    private GerenteDeExecucoes Gerente(ILancador host, IJanelaLocal? janela)
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = _pasta.Caminho,
            NomeDaMaquina = "MAQ-TESTE",
            Hostname = "maq-teste",
        };
        return new GerenteDeExecucoes(host, new PacotesDeAutomacao(config, TimeProvider.System, _registro), config, _registro, TimeProvider.System, () => false, janela);
    }

    private static string? Codigo((string Tipo, JsonObject Payload)? resposta) => resposta?.Payload["rejection_code"]?.GetValue<string>();

    private static JsonObject OfertaLocal(string tentativa, string automacao)
    {
        JsonObject oferta = Oferta(tentativa, local: true);
        oferta["automation"]!["id"] = automacao;
        return oferta;
    }

    private static JsonObject Oferta(string tentativa, bool local)
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem["payload"]!.DeepClone().AsObject();
        oferta["execution_attempt_id"] = tentativa;
        oferta["execution_mode"] = "background";
        oferta["required_capabilities"] = new JsonArray();
        if (local)
        {
            oferta["automation"]!["local"] = true;
            oferta.Remove("package");
        }

        return oferta;
    }

    private sealed class LancadorDeTeste(ContaDeExecucao? conta) : ILancador
    {
        public ContaDeExecucao? Conta { get; } = conta;

        public Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento) =>
            throw new FalhaAoLancar("TESTE", "este teste não lança processos");
    }

    private sealed class JanelaDeTeste(ContaDeExecucao? conta) : IJanelaLocal
    {
        public HashSet<string> Confirmadas { get; } = [];

        public ContaDeExecucao? Conta { get; } = conta;

        public bool UsarConfirmacao(string automationId) => Confirmadas.Remove(automationId);

        public Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento) =>
            throw new FalhaAoLancar("TESTE", "este teste não lança processos");
    }
}
