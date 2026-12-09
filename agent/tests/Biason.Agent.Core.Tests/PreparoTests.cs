using System.Net;
using System.Net.Http.Headers;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using Biason.Agent.Core.Comandos;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Fila;
using Biason.Agent.Core.Portal;
using Biason.Agent.Core.Requisitos;
using Biason.Agent.Core.Versoes;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Tests;

/// <summary>
/// Fase 3: o preparo antecipado conta cada passo ao Portal (baixando com o progresso no máximo a cada 10 s, verificando,
/// preparando, ok, falhou, nao_atende), confere os requisitos antes de baixar e continua um download cortado de onde parou
/// (Range; 206 acrescenta, 200 recomeça), sempre conferindo tamanho, SHA-256 e a cadeia. O Portal é falso, sem rede.
/// </summary>
public sealed class PreparoTests : IDisposable
{
    private const string Chave = "conferencia-fiscal";
    private const string Versao = "1.1.0";
    private const long Revisao = 7;

    private static readonly DateTimeOffset Agora = new(2026, 11, 30, 12, 0, 0, TimeSpan.Zero);

    private readonly PastaTemporaria _pasta = new();
    private readonly RelogioDeTeste _relogio = new(Agora);
    private readonly PublicacaoDeTeste _publicacao = new();
    private readonly Registro _registro;
    private readonly PortalFalso _portalFalso = new();
    private readonly PortalHttps _portal;
    private readonly PacotesDeAutomacao _pacotes;
    private readonly List<(DateTimeOffset Em, JsonObject Item)> _contados = [];
    private readonly byte[] _pacote;

    public PreparoTests()
    {
        _registro = new Registro(Path.Combine(_pasta.Caminho, "logs"), "teste", _relogio, noConsole: false, noWindows: false);
        string raiz = Path.Combine(_pasta.Caminho, "raiz.pem");
        File.WriteAllText(raiz, _publicacao.RaizPem);
        var config = new Configuracao
        {
            Portal = new Uri("https://portal.teste"),
            ArquivoDaCa = "ca.pem",
            PastaDeDados = Path.Combine(_pasta.Caminho, "dados"),
            NomeDaMaquina = "TESTE",
            Hostname = "teste",
            ArquivoDaRaiz = raiz,
        };
        _pacotes = new PacotesDeAutomacao(config, _relogio, _registro);

        // ~200 KB que não comprimem: o download leva várias leituras.
        byte[] dados = new byte[200_000];
        new Random(58).NextBytes(dados);
        var arquivos = new Dictionary<string, byte[]>(StringComparer.Ordinal)
        {
            ["rodar.ps1"] = Encoding.UTF8.GetBytes("Write-Output 'conferido'"),
            ["dados.bin"] = dados,
        };
        var entrada = new JsonObject { ["modo"] = "segundo_plano", ["tipo"] = "powershell-script", ["caminho"] = "rodar.ps1" };
        (byte[] envelope, _pacote) = _publicacao.Automacao(Chave, Versao, arquivos, entrada);

        string rota = $"{PortalHttps.Base}/preparos/{Chave}/{Versao}";
        _portalFalso.Rotas[$"{rota}/manifesto"] = envelope;
        _portalFalso.Rotas[$"{rota}/pacote"] = _pacote;
        _portalFalso.Rotas[$"{PortalHttps.Base}/confianca/declaracao"] = _publicacao.Declaracao(Agora.AddDays(-1));
        _portal = new PortalHttps(new Uri("https://portal.teste"), _portalFalso);
    }

    private string Recebido => _pacotes.ArquivoRecebido(TipoDePublicacao.Automacao, Chave, Versao);

    private string PastaDoPacote => Path.Combine(_pacotes.PastaDasAutomacoes, Chave, Versao, PacotesDeAutomacao.PastaDoPacote);

    public void Dispose()
    {
        PacotesDeAutomacao.ApagarPasta(_pacotes.PastaDasAutomacoes); // os arquivos conferidos ficam só leitura
        _portal.Dispose();
        _portalFalso.Dispose();
        _registro.Dispose();
        _publicacao.Dispose();
        _pasta.Dispose();
    }

    // ------------------------------------------------------------------ estados e progresso

    [Fact]
    public async Task Cada_passo_e_contado_e_o_progresso_sai_no_maximo_a_cada_10_s()
    {
        // Sem requisitos, não confere nada (como antes da Fase 3).
        var conferencia = new ConferenciaDosRequisitos(() => throw new InvalidOperationException("não devia conferir"));
        PreparoAntecipado preparo = Preparo(conferencia);
        int preparou = 0;
        preparo.Preparou = () => preparou++;
        _portalFalso.Bloco = 8_192;
        _portalFalso.AoEntregar = () => _relogio.Avancar(TimeSpan.FromSeconds(3));

        // Um download parado há mais de 7 dias (de uma versão que saiu) é apagado; o de agora fica.
        Directory.CreateDirectory(Path.GetDirectoryName(Recebido)!);
        string velho = _pacotes.ArquivoRecebido(TipoDePublicacao.Automacao, "outra", "0.1.0");
        File.WriteAllBytes(velho, [1, 2, 3]);
        File.SetLastWriteTimeUtc(velho, Agora.UtcDateTime.AddDays(-8));

        Assert.True(await Convergir(preparo, Automacao()));

        Assert.Equal(["baixando", "verificando", "preparando", "ok"], Estados().Distinct());
        var baixando = _contados.Where(c => Estado(c.Item) == "baixando").ToList();
        Assert.True(baixando.Count >= 3, $"{baixando.Count} andamentos de download");
        Assert.True(baixando.Count < _portalFalso.Leituras / 2, $"{baixando.Count} andamentos para {_portalFalso.Leituras} leituras");
        Assert.Equal(0, baixando[0].Item["progresso"]!.GetValue<int>());
        for (int i = 1; i < baixando.Count; i++)
        {
            Assert.True(baixando[i].Em - baixando[i - 1].Em >= PreparoAntecipado.IntervaloDoProgresso);
            Assert.True(baixando[i].Item["progresso"]!.GetValue<int>() > baixando[i - 1].Item["progresso"]!.GetValue<int>());
            Assert.Equal(baixando[0].Item["since"]!.GetValue<string>(), baixando[i].Item["since"]!.GetValue<string>()); // o since é do estado
        }

        JsonObject ok = _contados[^1].Item;
        Assert.Equal(["kind", "key", "version", "state", "since"], ok.Select(c => c.Key));
        Assert.Equal("automation", ok["kind"]!.GetValue<string>());
        Assert.Null(_contados.Single(c => Estado(c.Item) == "verificando").Item["progresso"]);
        Assert.Equal(1, preparou);
        Assert.Null(Assert.Single(_portalFalso.Pedidos, p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal)).Desde);
        Assert.False(File.Exists(Recebido));
        Assert.False(File.Exists(velho));
        Assert.True(File.Exists(Path.Combine(PastaDoPacote, "rodar.ps1")));

        // Pronta: a próxima volta não baixa nem conta nada.
        int pedidos = _portalFalso.Pedidos.Count;
        int contados = _contados.Count;
        Assert.True(await Convergir(preparo, Automacao()));
        Assert.Equal(pedidos, _portalFalso.Pedidos.Count);
        Assert.Equal(contados, _contados.Count);
    }

    // ------------------------------------------------------------------ continuar o download

    [Fact]
    public async Task Download_cortado_fica_falhou_e_a_proxima_volta_continua_de_onde_parou_com_206()
    {
        PreparoAntecipado preparo = Preparo();
        _portalFalso.CortarEm = 60_000;

        Assert.False(await Convergir(preparo, Automacao()));
        JsonObject falhou = _contados[^1].Item;
        Assert.Equal("falhou", Estado(falhou));
        Assert.Equal("PACKAGE_UNAVAILABLE", falhou["error_code"]!.GetValue<string>());
        Assert.Equal(60_000, new FileInfo(Recebido).Length); // o que chegou fica
        Assert.False(Directory.Exists(PastaDoPacote));

        _contados.Clear();
        Assert.True(await Convergir(preparo, Automacao()));
        (string _, long? desde, HttpStatusCode resposta) = _portalFalso.Pedidos.Last(p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal));
        Assert.Equal(60_000, desde);
        Assert.Equal(HttpStatusCode.PartialContent, resposta);
        Assert.Equal((int)(60_000L * 100 / _pacote.Length), _contados[0].Item["progresso"]!.GetValue<int>()); // começa de onde parou
        Assert.Equal("ok", Estado(_contados[^1].Item));
        Assert.Null(_contados[^1].Item["error_code"]);
        Assert.False(File.Exists(Recebido));
        Assert.True(File.Exists(Path.Combine(PastaDoPacote, "dados.bin")));
    }

    [Fact]
    public async Task Portal_que_ignora_o_range_manda_tudo_e_o_download_recomeca_do_zero()
    {
        PreparoAntecipado preparo = Preparo();
        _portalFalso.CortarEm = 90_000;
        Assert.False(await Convergir(preparo, Automacao()));
        Assert.Equal(90_000, new FileInfo(Recebido).Length);

        _portalFalso.IgnorarRange = true;
        Assert.True(await Convergir(preparo, Automacao()));
        (string _, long? desde, HttpStatusCode resposta) = _portalFalso.Pedidos.Last(p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal));
        Assert.Equal(90_000, desde);
        Assert.Equal(HttpStatusCode.OK, resposta);
        Assert.Equal("ok", Estado(_contados[^1].Item));
        Assert.False(File.Exists(Recebido));
    }

    [Fact]
    public async Task Parcial_estragado_nao_confere_e_apagado_e_a_volta_seguinte_baixa_inteiro()
    {
        PreparoAntecipado preparo = Preparo();
        Directory.CreateDirectory(Path.GetDirectoryName(Recebido)!);
        File.WriteAllBytes(Recebido, new byte[50_000]); // zeros: a continuação (206) não confere com o SHA-256

        Assert.False(await Convergir(preparo, Automacao()));
        Assert.Equal(50_000, _portalFalso.Pedidos.Last(p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal)).Desde);
        Assert.Equal("verificando", Estado(_contados[^2].Item));
        Assert.Equal("falhou", Estado(_contados[^1].Item));
        Assert.Equal("PACKAGE_PREPARATION_FAILED", _contados[^1].Item["error_code"]!.GetValue<string>());
        Assert.False(File.Exists(Recebido)); // não serve: sai
        Assert.False(Directory.Exists(PastaDoPacote));

        Assert.True(await Convergir(preparo, Automacao()));
        Assert.Null(_portalFalso.Pedidos.Last(p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal)).Desde);
        Assert.Equal("ok", Estado(_contados[^1].Item));
    }

    [Fact]
    public async Task Pacote_ja_inteiro_no_disco_so_e_conferido()
    {
        PreparoAntecipado preparo = Preparo();
        Directory.CreateDirectory(Path.GetDirectoryName(Recebido)!);
        File.WriteAllBytes(Recebido, _pacote); // chegou inteiro e o processo caiu antes de conferir

        Assert.True(await Convergir(preparo, Automacao()));
        Assert.DoesNotContain(_portalFalso.Pedidos, p => p.Rota.EndsWith("/pacote", StringComparison.Ordinal));
        Assert.Equal("ok", Estado(_contados[^1].Item));
    }

    // ------------------------------------------------------------------ conferência dos requisitos

    [Fact]
    public async Task Maquina_que_nao_atende_nao_prepara_e_volta_a_conferir_na_proxima_volta()
    {
        JsonObject perfil = RequisitosTests.Perfil(sessao: true, ("EXCEL.EXE", "15.0.5023.1000"));
        var conferencia = new ConferenciaDosRequisitos(() => perfil, RequisitosTests.SempreConecta);
        PreparoAntecipado preparo = Preparo(conferencia);
        JsonObject requisitos = RequisitosTests.Requisitos("segundo_plano",
            RequisitosTests.Programa("excel", ">=16", obrigatorio: true, "Microsoft Excel", ("executavel", "excel.exe")),
            RequisitosTests.Programa("dominio", null, obrigatorio: true, null)); // sem regras: não barra

        Assert.False(await Convergir(preparo, Automacao(requisitos)));
        JsonObject naoAtende = Assert.Single(_contados).Item;
        Assert.Equal("nao_atende", Estado(naoAtende));
        Assert.Equal(
            """[{"requisito":"excel >=16","detalhe":"Achado EXCEL.EXE 15.0.5023.1000: a versão não cabe em >=16."}]""",
            naoAtende["motivos"]!.ToJsonString(new System.Text.Json.JsonSerializerOptions { Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping }));
        Assert.Null(naoAtende["error_code"]);
        Assert.Empty(_portalFalso.Pedidos); // nem o manifesto

        // Nada mudou: não conta de novo.
        _relogio.Avancar(TimeSpan.FromMinutes(1));
        Assert.False(await Convergir(preparo, Automacao(requisitos)));
        Assert.Single(_contados);
        Assert.Empty(_portalFalso.Pedidos);

        // Instalaram o Excel 16: prepara.
        perfil = RequisitosTests.Perfil(sessao: true, ("EXCEL.EXE", "16.0.18129.20158"));
        Assert.True(await Convergir(preparo, Automacao(requisitos)));
        Assert.Equal(["nao_atende", "baixando", "verificando", "preparando", "ok"], Estados().Distinct());
        Assert.Null(_contados[^1].Item["motivos"]);
    }

    [Fact]
    public async Task Automacao_de_tela_sem_area_de_trabalho_fica_nao_atende()
    {
        var conferencia = new ConferenciaDosRequisitos(() => RequisitosTests.Perfil(sessao: false), RequisitosTests.SempreConecta);
        PreparoAntecipado preparo = Preparo(conferencia);

        Assert.False(await Convergir(preparo, Automacao(RequisitosTests.Requisitos("tela"))));
        JsonObject item = Assert.Single(_contados).Item;
        Assert.Equal("nao_atende", Estado(item));
        Assert.Equal("modo tela", item["motivos"]![0]!["requisito"]!.GetValue<string>());
        Assert.Empty(_portalFalso.Pedidos);
    }

    // ------------------------------------------------------------------ mensagens

    [Fact]
    public void Sinal_de_vida_leva_a_revisao_aplicada()
    {
        JsonObject sinal = Presenca.SinalDeVida(Agora, "0.6.0", TimeSpan.FromMinutes(5), _pasta.Caminho, revisaoAplicada: 42);
        Assert.Equal(42, sinal["desired_state_revision_applied"]!.GetValue<long>());
        Assert.Equal(0, Presenca.SinalDeVida(Agora, "0.6.0", TimeSpan.Zero, _pasta.Caminho, revisaoAplicada: -1)["desired_state_revision_applied"]!.GetValue<long>());
    }

    [Fact]
    public void Andamento_grande_demais_perde_motivos_e_depois_itens_mas_cabe()
    {
        var itens = new JsonArray(new JsonObject { ["kind"] = "agent", ["key"] = "portal-biason", ["version"] = "0.6.0", ["state"] = "ok", ["since"] = "2026-11-30T12:00:00.000Z" });
        for (int i = 0; i < 400; i++)
        {
            itens.Add(new JsonObject
            {
                ["kind"] = "automation",
                ["key"] = $"automacao-{i:000}",
                ["version"] = "1.0.0",
                ["state"] = "nao_atende",
                ["since"] = "2026-11-30T12:00:00.000Z",
                ["motivos"] = new JsonArray(Enumerable.Range(0, 20)
                    .Select(m => (JsonNode?)new JsonObject { ["requisito"] = new string('r', 120), ["detalhe"] = new string('d', 300) }).ToArray()),
            });
        }

        var status = new JsonObject { ["revision"] = 3, ["items"] = itens };
        int limite = P.MaximoDe("agent.desired_state.status") - 1_024;
        Atualizador.Caber(status, limite);

        Assert.True(Encoding.UTF8.GetByteCount(status.ToJsonString()) <= limite);
        JsonArray restantes = status["items"]!.AsArray();
        Assert.Equal("agent", restantes[0]!["kind"]!.GetValue<string>());
        Assert.True(restantes.Count > 1);
        Assert.All(restantes.Skip(1), item => Assert.Single(item!["motivos"]!.AsArray()));

        // O que já cabe fica como está.
        var pequeno = new JsonObject { ["revision"] = 3, ["items"] = new JsonArray(itens[1]!.DeepClone()) };
        string antes = pequeno.ToJsonString();
        Atualizador.Caber(pequeno, limite);
        Assert.Equal(antes, pequeno.ToJsonString());
    }

    [Fact]
    public void Pedido_de_capacidades_tambem_pede_o_inventario()
    {
        // Antes do expires_at do exemplo.
        var relogio = new RelogioDeTeste(new DateTimeOffset(2026, 1, 1, 0, 0, 0, TimeSpan.Zero));
        using var pasta = new PastaTemporaria();
        using var fila = new FilaLocal(pasta.Caminho, relogio);
        int pedidos = 0;
        var tratador = new TratadorDeComandos(fila, () => relogio.GetUtcNow(), () => Presenca.Capacidades(relogio.GetUtcNow(), "0.1.0", noTpm: true),
            pedirInventario: () => pedidos++);
        JsonObject pedido = Contratos.Exemplos("valid", "portal-to-agent").Single(e => e.Nome == "agent.capabilities.request.json").Mensagem;

        (string tipo, _) = Assert.Single(tratador.Tratar(pedido).ParaAFila);
        Assert.Equal("agent.capabilities.updated", tipo);
        Assert.Equal(1, pedidos);
    }

    // ------------------------------------------------------------------ apoio

    private PreparoAntecipado Preparo(ConferenciaDosRequisitos? conferencia = null) =>
        new(_pacotes, new AmbientesPython(_pacotes, _registro), _registro, _relogio, conferencia);

    private Task<bool> Convergir(PreparoAntecipado preparo, JsonArray automacoes) =>
        preparo.ConvergirAsync(Revisao, automacoes, new JsonArray(), _portal, () => "ast_teste", () => true,
            () => _contados.Add((_relogio.GetUtcNow(), (JsonObject)preparo.Itens(Revisao).Single().DeepClone())), CancellationToken.None);

    private static JsonArray Automacao(JsonObject? requisitos = null)
    {
        var item = new JsonObject { ["kind"] = "A", ["key"] = Chave, ["version"] = Versao };
        if (requisitos is not null)
        {
            item["requisitos"] = requisitos.DeepClone();
        }

        return new JsonArray(item);
    }

    private IEnumerable<string> Estados() => _contados.Select(c => Estado(c.Item));

    private static string Estado(JsonObject item) => item["state"]!.GetValue<string>();

    /// <summary>
    /// O Portal sem rede: as rotas dão os bytes; o pacote responde ao Range com 206 (ou com 200, se
    /// <see cref="IgnorarRange"/>), entrega <see cref="Bloco"/> bytes por leitura e pode cortar uma vez no meio.
    /// </summary>
    private sealed class PortalFalso : HttpMessageHandler
    {
        private readonly Lock _trava = new();

        public Dictionary<string, byte[]> Rotas { get; } = new(StringComparer.Ordinal);

        public List<(string Rota, long? Desde, HttpStatusCode Resposta)> Pedidos { get; } = [];

        public bool IgnorarRange { get; set; }

        /// <summary>A próxima entrega do pacote para (com <see cref="IOException"/>) ao chegar neste byte; vale uma vez.</summary>
        public long? CortarEm { get; set; }

        public int Bloco { get; set; } = 16_384;

        public Action? AoEntregar { get; set; }

        public int Leituras { get; private set; }

        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage pedido, CancellationToken cancelamento)
        {
            string rota = pedido.RequestUri!.AbsolutePath;
            long? desde = pedido.Headers.Range?.Ranges.Single().From;
            Assert.Equal("Bearer", pedido.Headers.Authorization?.Scheme);
            HttpResponseMessage resposta;
            if (!Rotas.TryGetValue(rota, out byte[]? corpo))
            {
                resposta = new HttpResponseMessage(HttpStatusCode.NotFound) { Content = new ByteArrayContent([]) };
            }
            else if (!rota.EndsWith("/pacote", StringComparison.Ordinal))
            {
                resposta = new HttpResponseMessage(HttpStatusCode.OK) { Content = new ByteArrayContent(corpo) };
            }
            else
            {
                long inicio = desde is long n && !IgnorarRange ? n : 0;
                if (inicio >= corpo.Length)
                {
                    resposta = new HttpResponseMessage(HttpStatusCode.RequestedRangeNotSatisfiable) { Content = new ByteArrayContent([]) };
                }
                else
                {
                    long? corte = CortarEm;
                    CortarEm = null;
                    var conteudo = new StreamContent(new Entrega(this, corpo, inicio, corte));
                    conteudo.Headers.ContentLength = corpo.Length - inicio;
                    resposta = new HttpResponseMessage(inicio > 0 ? HttpStatusCode.PartialContent : HttpStatusCode.OK) { Content = conteudo };
                    if (inicio > 0)
                    {
                        conteudo.Headers.ContentRange = new ContentRangeHeaderValue(inicio, corpo.Length - 1, corpo.Length);
                    }
                }
            }

            lock (_trava)
            {
                Pedidos.Add((rota, desde, resposta.StatusCode));
            }

            return Task.FromResult(resposta);
        }

        private sealed class Entrega(PortalFalso portal, byte[] corpo, long inicio, long? corte) : Stream
        {
            private long _posicao = inicio;

            public override bool CanRead => true;

            public override bool CanSeek => false;

            public override bool CanWrite => false;

            public override long Length => throw new NotSupportedException();

            public override long Position
            {
                get => throw new NotSupportedException();
                set => throw new NotSupportedException();
            }

            public override int Read(byte[] buffer, int offset, int count)
            {
                if (corte is long ate && _posicao >= ate)
                {
                    throw new IOException("a conexão caiu (teste)");
                }

                long fim = Math.Min(corpo.Length, corte ?? long.MaxValue);
                int quantos = (int)Math.Min(Math.Min(count, portal.Bloco), fim - _posicao);
                if (quantos <= 0)
                {
                    return 0;
                }

                Array.Copy(corpo, _posicao, buffer, offset, quantos);
                _posicao += quantos;
                portal.Leituras++;
                portal.AoEntregar?.Invoke();
                return quantos;
            }

            public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancelamento = default)
            {
                byte[] temporario = new byte[buffer.Length];
                int lidos = Read(temporario, 0, temporario.Length);
                temporario.AsSpan(0, lidos).CopyTo(buffer.Span);
                return ValueTask.FromResult(lidos);
            }

            public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancelamento) =>
                Task.FromResult(Read(buffer, offset, count));

            public override void Flush()
            {
            }

            public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();

            public override void SetLength(long value) => throw new NotSupportedException();

            public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
        }
    }
}
