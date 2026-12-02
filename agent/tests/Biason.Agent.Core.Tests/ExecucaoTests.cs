using System.IO.Pipes;
using System.Security.Principal;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 5: o canal da tentativa (token, cliente de fora da execução, sequência repetida, comandos) e a admissão das ofertas
/// (tela sozinha, limite de simultâneas, sem host de sessão, trocando de versão, capacidade que a máquina não tem).
/// </summary>
public sealed class ExecucaoTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly Registro _registro;
    private readonly string _eu;

    public ExecucaoTests()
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
    public async Task Canal_recusa_token_errado_e_aceita_o_da_tentativa()
    {
        var recebidos = new List<JsonObject>();
        await using var canal = new CanalDaAutomacao(_eu, e => Guardar(recebidos, e), _registro, TimeProvider.System) { PidPermitido = Environment.ProcessId };
        canal.Abrir();

        await using (Cliente errado = await Cliente.ConectarAsync(canal.Nome))
        {
            JsonObject resposta = await errado.PedirAsync(new JsonObject { ["tipo"] = "ola", ["token"] = "outro" });
            Assert.Equal("erro", resposta["tipo"]!.GetValue<string>());
            Assert.Equal("token_invalido", resposta["motivo"]!.GetValue<string>());
        }

        await using Cliente cliente = await Cliente.ConectarAsync(canal.Nome);
        JsonObject ok = await cliente.PedirAsync(new JsonObject { ["tipo"] = "ola", ["token"] = canal.Token });
        Assert.Equal("ok", ok["tipo"]!.GetValue<string>());
        Assert.Equal(0, ok["ultima_sequencia"]!.GetValue<long>());
        Assert.Empty(recebidos);
    }

    [Fact]
    public async Task Canal_repassa_cada_evento_uma_vez_e_manda_os_comandos_antes_da_resposta()
    {
        var recebidos = new List<JsonObject>();
        await using var canal = new CanalDaAutomacao(_eu, e => Guardar(recebidos, e), _registro, TimeProvider.System) { PidPermitido = Environment.ProcessId };
        canal.Abrir();
        await using Cliente cliente = await Cliente.ConectarAsync(canal.Nome);
        await cliente.PedirAsync(new JsonObject { ["tipo"] = "ola", ["token"] = canal.Token });

        JsonObject ack = await cliente.PedirAsync(new JsonObject { ["tipo"] = "evento", ["evento"] = Evento(1, "log", new JsonObject { ["nivel"] = "info", ["texto"] = "oi" }) });
        Assert.Equal("ack", ack["tipo"]!.GetValue<string>());
        Assert.Equal(1, ack["sequencia"]!.GetValue<long>());
        await cliente.PedirAsync(new JsonObject { ["tipo"] = "evento", ["evento"] = Evento(1, "log", new JsonObject { ["nivel"] = "info", ["texto"] = "oi" }) });
        Assert.Single(recebidos);

        JsonObject invalido = await cliente.PedirAsync(new JsonObject { ["tipo"] = "evento", ["evento"] = Evento(2, "inventado", new JsonObject()) });
        Assert.Equal("tipo_invalido", invalido["motivo"]!.GetValue<string>());

        await cliente.PedirAsync(new JsonObject { ["tipo"] = "evento", ["evento"] = Evento(2, "execucao.concluida", new JsonObject { ["situacao"] = "atencao" }) });
        Assert.Equal("atencao", canal.FimDeclarado?["situacao"]?.GetValue<string>());
        Assert.Equal(2, canal.UltimaSequencia);

        canal.Comandar("parar_apos_item");
        JsonObject comando = await cliente.PedirAsync(new JsonObject { ["tipo"] = "ping" });
        Assert.Equal("comando", comando["tipo"]!.GetValue<string>());
        Assert.Equal("parar_apos_item", comando["comando"]!["type"]!.GetValue<string>());
        Assert.Equal("automation-events/1", comando["comando"]!["protocol_version"]!.GetValue<string>());
        Assert.Equal("pong", (await cliente.LerAsync())["tipo"]!.GetValue<string>());

        // A automação reconecta: o ok diz até onde já chegou.
        await cliente.DisposeAsync();
        await using Cliente de_novo = await Cliente.ConectarAsync(canal.Nome);
        JsonObject retomada = await de_novo.PedirAsync(new JsonObject { ["tipo"] = "ola", ["token"] = canal.Token });
        Assert.Equal(2, retomada["ultima_sequencia"]!.GetValue<long>());
    }

    [Fact]
    public async Task Canal_recusa_processo_de_fora_da_execucao()
    {
        await using var canal = new CanalDaAutomacao(_eu, _ => ValueTask.CompletedTask, _registro, TimeProvider.System) { PidPermitido = 4 };
        canal.Abrir();
        await using Cliente cliente = await Cliente.ConectarAsync(canal.Nome);
        await cliente.EscreverAsync(new JsonObject { ["tipo"] = "ola", ["token"] = canal.Token });
        Assert.Null(await cliente.LerOuFimAsync());
        Assert.Equal(0, canal.Conexoes);
    }

    [Fact]
    public void Conferencia_minima_do_evento()
    {
        Assert.Null(CanalDaAutomacao.Motivo(Evento(1, "log", new JsonObject())));
        Assert.Equal("versao_invalida", CanalDaAutomacao.Motivo(Evento(1, "log", new JsonObject(), versao: "automation-events/2")));
        Assert.Equal("sequencia_invalida", CanalDaAutomacao.Motivo(Evento(0, "log", new JsonObject())));
        JsonObject semPayload = Evento(1, "log", new JsonObject());
        semPayload.Remove("payload");
        Assert.Equal("evento_incompleto", CanalDaAutomacao.Motivo(semPayload));
    }

    [Fact]
    public void Oferta_sem_host_de_sessao_e_recusada_sem_ser_falha()
    {
        GerenteDeExecucoes gerente = Gerente(new LancadorParado(null));
        (string tipo, JsonObject payload) = gerente.Ofertar(Oferta("att_1", "background"))!.Value;
        Assert.Equal("execution.rejected", tipo);
        Assert.Equal("CAPABILITY_UNAVAILABLE", payload["rejection_code"]!.GetValue<string>());
        Assert.False(gerente.PodeExecutar);
        Assert.Equal(0, gerente.Pools()["background"]!["recommended_total"]!.GetValue<int>());
    }

    [Fact]
    public void Tela_ocupa_a_maquina_sozinha_e_o_resto_vai_ate_o_limite()
    {
        GerenteDeExecucoes gerente = Gerente(new LancadorParado(new ContaDeExecucao(_eu, Interativa: true)));
        Assert.Equal("execution.accepted", gerente.Ofertar(Oferta("att_1", "background"))!.Value.Tipo);
        Assert.Equal("execution.accepted", gerente.Ofertar(Oferta("att_1", "background"))!.Value.Tipo); // a mesma de novo
        Assert.Equal("AGENT_OVERLOADED", Codigo(gerente.Ofertar(Oferta("att_2", "interactive"))));
        Assert.Equal("execution.accepted", gerente.Ofertar(Oferta("att_3", "browser"))!.Value.Tipo);
        Assert.Equal("AGENT_OVERLOADED", Codigo(gerente.Ofertar(Oferta("att_4", "background"))));
        Assert.Equal(1, gerente.Pools()["background"]!["used"]!.GetValue<int>());
        Assert.Equal(1, gerente.Pools()["interactive"]!["recommended_total"]!.GetValue<int>());

        Assert.True(gerente.Cancelar(new JsonObject { ["execution_attempt_id"] = "att_1", ["mode"] = "agora" }));
        Assert.True(gerente.Cancelar(new JsonObject { ["execution_attempt_id"] = "att_3", ["mode"] = "agora" }));
        Assert.Equal("execution.accepted", gerente.Ofertar(Oferta("att_5", "interactive"))!.Value.Tipo);
        Assert.Equal("AGENT_OVERLOADED", Codigo(gerente.Ofertar(Oferta("att_6", "background"))));
    }

    [Fact]
    public void Tela_sem_sessao_com_tela_capacidade_desconhecida_e_troca_de_versao_sao_recusadas()
    {
        GerenteDeExecucoes semTela = Gerente(new LancadorParado(new ContaDeExecucao(_eu, Interativa: false)));
        Assert.Equal("INTERACTIVE_SESSION_UNAVAILABLE", Codigo(semTela.Ofertar(Oferta("att_1", "interactive"))));

        JsonObject comPlaywright = Oferta("att_2", "browser");
        comPlaywright["required_capabilities"] = new JsonArray(new JsonObject { ["key"] = "browser.playwright" });
        Assert.Equal("CAPABILITY_UNAVAILABLE", Codigo(semTela.Ofertar(comPlaywright)));

        GerenteDeExecucoes atualizando = Gerente(new LancadorParado(new ContaDeExecucao(_eu, Interativa: true)), atualizando: true);
        Assert.Equal("AGENT_UPDATING", Codigo(atualizando.Ofertar(Oferta("att_3", "background"))));
    }

    [Fact]
    public void Entrada_de_powershell_roda_o_script_do_pacote_e_recusa_caminho_de_fora()
    {
        string pacote = Path.Combine(_pasta.Caminho, "pacote");
        Directory.CreateDirectory(pacote);
        File.WriteAllText(Path.Combine(pacote, "rodar.ps1"), "Write-Output oi");
        var entrada = new EntradaDaAutomacao("segundo_plano", "powershell-script", "rodar.ps1", null, null, ["-Competencia", "11/2026"]);
        (string executavel, IReadOnlyList<string> argumentos) = entrada.Comando(pacote);
        Assert.Equal(EntradaDaAutomacao.PowerShell, executavel);
        Assert.Equal(["-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", Path.Combine(pacote, "rodar.ps1"), "-Competencia", "11/2026"], argumentos);
        Assert.False(entrada.UsaOCanal);

        var fora = new EntradaDaAutomacao("segundo_plano", "executable", "..\\fora.exe", null, null, []);
        Assert.Equal("PACKAGE_PREPARATION_FAILED", Assert.Throws<FalhaDoPacote>(() => fora.Comando(pacote)).Codigo);
        Assert.True(new EntradaDaAutomacao("segundo_plano", "python-module", null, "automacao", null, []).UsaOCanal);
    }

    [Fact]
    public void Entrada_python_roda_isolada_pelo_python_do_venv()
    {
        string python = Path.Combine(_pasta.Caminho, "venv", "Scripts", "python.exe");
        Directory.CreateDirectory(Path.GetDirectoryName(python)!);
        File.WriteAllText(python, "");
        var modulo = new EntradaDaAutomacao("tela", "python-module", null, "automacao.principal", null, ["--lote", "3"]);
        (string executavel, IReadOnlyList<string> argumentos) = modulo.Comando("pacote", python);
        Assert.Equal(python, executavel);
        Assert.Equal(["-I", "-B", "-X", "utf8", "-m", "automacao.principal", "--lote", "3"], argumentos);

        var funcao = new EntradaDaAutomacao("segundo_plano", "python-function", null, "automacao", "rodar", []);
        Assert.Equal(["-I", "-B", "-X", "utf8", "-c", EntradaDaAutomacao.ChamarFuncao, "automacao", "rodar"], funcao.Comando("pacote", python).Argumentos);

        // Sem o venv pronto, não roda (nunca cai no Python do PATH).
        Assert.Equal("RUNTIME_UNAVAILABLE", Assert.Throws<FalhaDoPacote>(() => modulo.Comando("pacote", null)).Codigo);
        var ruim = new EntradaDaAutomacao("segundo_plano", "python-module", null, "automacao;import os", null, []);
        Assert.Equal("PACKAGE_PREPARATION_FAILED", Assert.Throws<FalhaDoPacote>(() => ruim.Comando("pacote", python)).Codigo);
    }

    [Theory]
    [InlineData("3.13.9\n", "3.13.9")]
    [InlineData("# o Python desta automação\n\n3.12.10\n", "3.12.10")]
    public void Versao_do_python_vem_do_pacote(string conteudo, string esperada)
    {
        File.WriteAllText(Path.Combine(_pasta.Caminho, AmbientesPython.ArquivoDaVersao), conteudo);
        Assert.Equal(esperada, AmbientesPython.VersaoPedida(_pasta.Caminho));
    }

    [Theory]
    [InlineData(null)]
    [InlineData("3.13")]
    [InlineData("3.13.x")]
    [InlineData("3.13.9rc1")]
    [InlineData("..\\..\\3.13.9")]
    public void Versao_do_python_sem_o_numero_exato_e_recusada(string? conteudo)
    {
        if (conteudo is not null)
        {
            File.WriteAllText(Path.Combine(_pasta.Caminho, AmbientesPython.ArquivoDaVersao), conteudo);
        }

        Assert.Equal("RUNTIME_UNAVAILABLE", Assert.Throws<FalhaDoPacote>(() => AmbientesPython.VersaoPedida(_pasta.Caminho)).Codigo);
    }

    [Fact]
    public void Dependencias_exigem_versoes_e_hashes_sem_urls()
    {
        string arquivo = Path.Combine(_pasta.Caminho, "requirements.txt");
        string hash = new('a', 64);
        File.WriteAllText(arquivo, $"wheel-demo==1.0 ; python_version >= '3.12' \\\n    --hash=sha256:{hash}\n");
        AmbientesPython.ConferirDependencias(arquivo);

        File.WriteAllText(arquivo, $"wheel-demo @ https://exemplo.invalid/demo.whl --hash=sha256:{hash}");
        Assert.Equal("RUNTIME_PREPARATION_FAILED", Assert.Throws<FalhaDoPacote>(() => AmbientesPython.ConferirDependencias(arquivo)).Codigo);
    }

    [Fact]
    public async Task Canal_atende_pedidos_pelo_nucleo_e_recusa_evento_grande()
    {
        var pedidos = new List<(string Nome, JsonObject Dados)>();
        await using var canal = new CanalDaAutomacao(_eu, e => ValueTask.CompletedTask, _registro, TimeProvider.System, (nome, dados, _) =>
        {
            pedidos.Add((nome, dados));
            return Task.FromResult((201, new JsonObject { ["email_id"] = "eml_1" }));
        }) { PidPermitido = Environment.ProcessId };
        canal.Abrir();
        await using Cliente cliente = await Cliente.ConectarAsync(canal.Nome);
        await cliente.PedirAsync(new JsonObject { ["tipo"] = "ola", ["token"] = canal.Token });

        JsonObject resposta = await cliente.PedirAsync(new JsonObject
        {
            ["tipo"] = "pedido", ["id"] = "p1", ["pedido"] = "email", ["dados"] = new JsonObject { ["assunto"] = "oi" },
        });
        Assert.Equal("resposta", resposta["tipo"]!.GetValue<string>());
        Assert.Equal("p1", resposta["id"]!.GetValue<string>());
        Assert.Equal(201, resposta["status"]!.GetValue<int>());
        Assert.Equal("eml_1", resposta["corpo"]!["email_id"]!.GetValue<string>());
        Assert.Equal("email", Assert.Single(pedidos).Nome);

        JsonObject sem = await cliente.PedirAsync(new JsonObject { ["tipo"] = "pedido", ["pedido"] = "email", ["dados"] = new JsonObject() });
        Assert.Equal("pedido_incompleto", sem["motivo"]!.GetValue<string>());

        // Um evento não usa a linha maior dos pedidos.
        JsonObject grande = await cliente.PedirAsync(new JsonObject
        {
            ["tipo"] = "evento", ["evento"] = Evento(1, "log", new JsonObject { ["nivel"] = "info", ["texto"] = new string('x', 70_000) }),
        });
        Assert.Equal("evento_grande_demais", grande["motivo"]!.GetValue<string>());
    }

    [Fact]
    public void Ao_subir_apaga_as_sobras_mas_mantem_as_pastas_do_instalador()
    {
        string execucoes = Path.Combine(_pasta.Caminho, "execucoes");
        string cifrados = Path.Combine(_pasta.Caminho, "cifrados");
        Directory.CreateDirectory(Path.Combine(execucoes, "att_velha", "trabalho"));
        File.WriteAllText(Path.Combine(execucoes, "att_velha", "trabalho", "job.json"), "{}");
        File.SetAttributes(Path.Combine(execucoes, "att_velha", "trabalho", "job.json"), FileAttributes.ReadOnly);
        Directory.CreateDirectory(Path.Combine(cifrados, "att_velha"));
        File.WriteAllBytes(Path.Combine(cifrados, "att_velha", "img_1.bin"), [1, 2, 3]);

        _ = Gerente(new LancadorParado(null));

        Assert.True(Directory.Exists(execucoes) && Directory.Exists(cifrados));
        Assert.Empty(Directory.EnumerateFileSystemEntries(execucoes));
        Assert.Empty(Directory.EnumerateFileSystemEntries(cifrados));
    }

    [Fact]
    public void Mascara_troca_os_valores_ocultos_em_todo_texto_do_evento()
    {
        var mascara = new Mascara();
        mascara.Adicionar(["S3nh@-Forte", "abc", "S3nh@-Forte-2026"]);
        Assert.Equal(2, mascara.Quantos); // "abc" é curto demais
        var evento = new JsonObject
        {
            ["type"] = "log",
            ["payload"] = new JsonObject { ["texto"] = "entrou com S3nh@-Forte-2026 e S3nh@-Forte", ["lista"] = new JsonArray("S3nh@-Forte", 3) },
        };
        var mascarado = (JsonObject)mascara.Aplicar(evento)!;
        Assert.Equal("entrou com *** e ***", mascarado["payload"]!["texto"]!.GetValue<string>());
        Assert.Equal("***", mascarado["payload"]!["lista"]![0]!.GetValue<string>());
        Assert.Equal(3, mascarado["payload"]!["lista"]![1]!.GetValue<int>());
        Assert.Contains("S3nh@-Forte", evento.ToJsonString(), StringComparison.Ordinal); // o original não muda
        Assert.Equal("linha sem segredo", mascara.Aplicar("linha sem segredo"));
    }

    [Fact]
    public void Prints_ficam_cifrados_no_disco_e_so_abrem_na_memoria()
    {
        byte[] jpeg = [0xFF, 0xD8, .. Encoding.ASCII.GetBytes("conteudo do print com o CNPJ 12.345.678/0001-90")];
        string pasta = Path.Combine(_pasta.Caminho, "cifrados", "att_1");
        using (var prints = new PrintsCifrados(pasta))
        {
            prints.Guardar("img_1", jpeg);
            byte[] noDisco = File.ReadAllBytes(Path.Combine(pasta, "img_1.bin"));
            Assert.DoesNotContain("12.345.678", Encoding.ASCII.GetString(noDisco), StringComparison.Ordinal);
            Assert.Equal(jpeg, prints.Abrir("img_1"));

            // Trocado no disco: não abre (nem vira outro print).
            noDisco[^1] ^= 0xFF;
            File.WriteAllBytes(Path.Combine(pasta, "img_1.bin"), noDisco);
            Assert.Null(prints.Abrir("img_1"));

            Assert.Throws<ArgumentException>(() => prints.Guardar("img_2", Encoding.ASCII.GetBytes("nao e jpeg")));
            Assert.Throws<ArgumentException>(() => prints.Guardar("..\fora", jpeg));
            Assert.Null(prints.Abrir("nao_existe"));
        }

        Assert.False(Directory.Exists(pasta));

        // Outra tentativa (outra chave) não abre o print desta.
        using var primeira = new PrintsCifrados(Path.Combine(_pasta.Caminho, "cifrados", "att_2"));
        primeira.Guardar("img_3", jpeg);
        using var outra = new PrintsCifrados(primeira.Pasta);
        Assert.Null(outra.Abrir("img_3"));
    }

    private GerenteDeExecucoes Gerente(ILancador lancador, bool atualizando = false)
    {
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste.invalid"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = _pasta.Caminho,
            NomeDaMaquina = "MAQ-TESTE",
            Hostname = "maq-teste",
        };
        return new GerenteDeExecucoes(lancador, new PacotesDeAutomacao(config, TimeProvider.System, _registro), config, _registro, TimeProvider.System, () => atualizando);
    }

    private static string? Codigo((string Tipo, JsonObject Payload)? resposta) => resposta?.Payload["rejection_code"]?.GetValue<string>();

    private static JsonObject Oferta(string tentativa, string modo)
    {
        JsonObject oferta = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "execution.offer.json").Mensagem["payload"]!.DeepClone().AsObject();
        oferta["execution_attempt_id"] = tentativa;
        oferta["execution_mode"] = modo;
        oferta["required_capabilities"] = new JsonArray();
        return oferta;
    }

    private static JsonObject Evento(long sequencia, string tipo, JsonObject payload, string versao = "automation-events/1") => new()
    {
        ["protocol_version"] = versao,
        ["event_id"] = Guid.NewGuid().ToString(),
        ["sequence"] = sequencia,
        ["type"] = tipo,
        ["occurred_at"] = "2026-11-30T12:00:00Z",
        ["payload"] = payload,
    };

    private static ValueTask Guardar(List<JsonObject> lista, JsonObject evento)
    {
        lock (lista)
        {
            lista.Add(evento);
        }

        return ValueTask.CompletedTask;
    }

    private sealed class LancadorParado(ContaDeExecucao? conta) : ILancador
    {
        public ContaDeExecucao? Conta { get; } = conta;

        public Task<IProcessoLancado> LancarAsync(PedidoDeLancamento pedido, Action<LinhaDeSaida> aoSair, CancellationToken cancelamento) =>
            throw new FalhaAoLancar("TESTE", "este teste não lança processos");
    }

    /// <summary>O lado da automação no canal, como o SDK faz (linha a linha, pergunta e resposta).</summary>
    private sealed class Cliente : IAsyncDisposable
    {
        private readonly NamedPipeClientStream _pipe;
        private readonly StreamReader _leitor;

        private Cliente(NamedPipeClientStream pipe)
        {
            _pipe = pipe;
            _leitor = new StreamReader(pipe, Encoding.UTF8, detectEncodingFromByteOrderMarks: false, leaveOpen: true);
        }

        public static async Task<Cliente> ConectarAsync(string nome)
        {
            var pipe = new NamedPipeClientStream(".", nome, PipeDirection.InOut, PipeOptions.Asynchronous);
            await pipe.ConnectAsync(5000);
            return new Cliente(pipe);
        }

        public async Task<JsonObject> PedirAsync(JsonObject mensagem)
        {
            await EscreverAsync(mensagem);
            return await LerAsync();
        }

        public async Task EscreverAsync(JsonObject mensagem)
        {
            await _pipe.WriteAsync(Encoding.UTF8.GetBytes(mensagem.ToJsonString() + "\n"));
            await _pipe.FlushAsync();
        }

        public async Task<JsonObject> LerAsync() => await LerOuFimAsync() ?? throw new IOException("o canal fechou");

        public async Task<JsonObject?> LerOuFimAsync()
        {
            using var prazo = new CancellationTokenSource(TimeSpan.FromSeconds(10));
            string? linha = await _leitor.ReadLineAsync(prazo.Token);
            return linha is null ? null : JsonNode.Parse(linha)!.AsObject();
        }

        public async ValueTask DisposeAsync()
        {
            _leitor.Dispose();
            await _pipe.DisposeAsync();
        }
    }
}
