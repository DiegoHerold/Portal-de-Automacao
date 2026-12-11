using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Core.Execucao;
using Biason.Agent.Core.Implantacao;
using Biason.Agent.Comum;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>A versão instalada cujas rotinas rodam: a pasta conferida do pacote, o Python do venv e a descrição.</summary>
public sealed record VersaoParaManutencao(string PastaDoPacote, string Python, DescricaoDaVersao? Descricao);

/// <summary>O arquivo que a rotina gerou (backup) ou leu, como o SDK contou.</summary>
public sealed record ArquivoDaManutencao(string Caminho, long Tamanho, string Sha256);

public sealed record VerificacaoDaManutencao(string Nome, bool Ok, string? Detalhe);

/// <summary>A saída <c>biason-manutencao/1</c> do SDK, já conferida e mascarada.</summary>
/// <param name="Ok">Código de saída 0, <c>ok: true</c> e o formato e a ação certos.</param>
/// <param name="Codigo">Na falha, o código da rotina ou <c>DADOS_ROTINA_FALHOU</c>.</param>
public sealed record ResultadoDaManutencao(
    bool Ok,
    string? Codigo,
    string Mensagem,
    string? Identidade,
    int? Estrutura,
    bool DadosPresentes,
    ArquivoDaManutencao? Arquivo,
    IReadOnlyList<VerificacaoDaManutencao> Verificacoes);

/// <summary>O que rodar: a ação do SDK, a versão e as opções da linha de comando.</summary>
/// <param name="Ambiente">As variáveis da plataforma desta rotina (<c>PORTAL_CONJUNTO_DE_DADOS</c>, <c>PORTAL_ESTRUTURA_DOS_DADOS</c>).</param>
/// <param name="Variaveis">As variáveis da automação, pedidas ao Portal agora (as mesmas da execução).</param>
public sealed record PedidoDeManutencao(
    string Acao,
    string Chave,
    string Versao,
    VersaoParaManutencao Instalada,
    string? Arquivo = null,
    string? Identidade = null,
    string? NovaIdentidade = null,
    int? EstruturaAlvo = null,
    bool Substituir = false,
    IReadOnlyDictionary<string, string>? Ambiente = null,
    ValoresDoAmbiente? Variaveis = null);

/// <summary>
/// As rotinas de manutenção dos dados (<c>contracts/dados/v1</c>, "Rotinas de manutenção"): o Agent roda só as que a
/// versão declara em <c>manutencao</c> do <c>automation.yaml</c>, pelo SDK, como os testes de prontidão
/// (<see cref="TestesDeProntidao"/>): <c>python -I -B -X utf8 -c &lt;partida&gt; &lt;resultado.json&gt; manutencao &lt;ação&gt;
/// &lt;pasta da versão&gt; --json [opções]</c> no venv da versão instalada, pelo host de sessão, na conta que executa, sem
/// janela, com as variáveis de ambiente da execução e <c>PORTAL_PASTA_DE_DADOS</c>. A saída vai para um arquivo (o host
/// corta a saída por linha). Vale só código 0 com <c>ok: true</c>; o resto falha com o código da rotina ou
/// <c>DADOS_ROTINA_FALHOU</c>. Nada aqui lê ou manda o conteúdo dos dados.
/// </summary>
public sealed partial class RotinasDeManutencao
{
    public const string Formato = "biason-manutencao/1";

    private const int ResultadoMaximo = 1024 * 1024;

    private static readonly HashSet<string> SemHostDeSessao = new(StringComparer.Ordinal) { "SEM_HOST_DE_SESSAO", "HOST_CAIU", "SEM_RESPOSTA" };

    private readonly ILancador? _lancador;
    private readonly string _dados;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;

    /// <param name="lancador"><c>null</c>: sem host de sessão (as rotinas falham com <c>DADOS_SEM_HOST</c>).</param>
    public RotinasDeManutencao(ILancador? lancador, string pastaDeDados, Registro registro, TimeProvider relogio)
    {
        _lancador = lancador;
        _dados = pastaDeDados;
        _registro = registro;
        _relogio = relogio;
    }

    /// <summary>Há uma conta que executa conectada (alguém entrou no Windows com ela).</summary>
    public bool HostConectado => _lancador?.Conta is not null;

    /// <summary>O SID da conta que executa conectada (as pastas que ela escreve ganham a permissão dela).</summary>
    public string? SidDaConta => _lancador?.Conta?.Sid;

    /// <summary>
    /// A rotina do <c>automation.yaml</c> que cada ação do SDK usa (<c>testar_backup</c> restaura numa pasta à parte: a de
    /// <c>restaurar</c>).
    /// </summary>
    public static string RotinaDa(string acao) => acao switch
    {
        "testar_backup" => "restaurar",
        _ => acao,
    };

    /// <summary>A versão declara a rotina que a ação usa.</summary>
    public static bool Declara(DescricaoDaVersao? descricao, string acao) =>
        descricao?.Rotinas.ContainsKey(RotinaDa(acao)) == true;

    /// <summary>Validar e diagnosticar são curtas; backup, restauração e migração podem levar horas.</summary>
    public static TimeSpan TempoDa(string acao) => acao switch
    {
        "validar" or "diagnosticar" or "verificar_estrutura" or "inicializar" => TimeSpan.FromMinutes(10),
        _ => TimeSpan.FromHours(4),
    };

    /// <exception cref="FalhaDosDados">Rotina não declarada (<c>DADOS_ROTINA_AUSENTE</c>) ou sem host de sessão (<c>DADOS_SEM_HOST</c>).</exception>
    public async Task<ResultadoDaManutencao> RodarAsync(PedidoDeManutencao pedido, CancellationToken cancelamento)
    {
        ArgumentNullException.ThrowIfNull(pedido);
        if (!Declara(pedido.Instalada.Descricao, pedido.Acao))
        {
            throw new FalhaDosDados(CodigosDosDados.RotinaAusente,
                $"a versão {pedido.Versao} não declara a rotina {RotinaDa(pedido.Acao)} em manutencao do automation.yaml", recusado: true);
        }

        if (_lancador?.Conta is not { } conta)
        {
            throw new FalhaDosDados(CodigosDosDados.SemHost,
                "ninguém entrou no Windows com a conta que executa: as rotinas de manutenção rodam na sessão dela", recusado: true);
        }

        string raiz = Path.Combine(_dados, "execucoes", "manutencao-" + Convert.ToHexStringLower(
            SHA256.HashData(Encoding.UTF8.GetBytes($"{pedido.Chave}/{pedido.Versao}/{pedido.Acao}/{Guid.NewGuid():N}")))[..12]);
        string trabalho = Path.Combine(raiz, "trabalho");
        string resultado = Path.Combine(raiz, "resultado.json");
        PastaDaConta.Criar(raiz, conta.Sid);
        Directory.CreateDirectory(trabalho);
        try
        {
            return await LancarAsync(pedido, conta, trabalho, resultado, cancelamento);
        }
        finally
        {
            try
            {
                PacotesDeAutomacao.ApagarPasta(raiz);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
            {
                // Sobra: a próxima partida do núcleo limpa execucoes\.
            }
        }
    }

    private async Task<ResultadoDaManutencao> LancarAsync(PedidoDeManutencao pedido, ContaDeExecucao conta, string trabalho, string resultado,
        CancellationToken cancelamento)
    {
        var mascara = new Mascara();
        ValoresDoAmbiente variaveis = pedido.Variaveis ?? ValoresDoAmbiente.Vazio;
        mascara.Adicionar(variaveis.ParaMascarar);
        // As variáveis da automação primeiro; as da plataforma valem por cima (como na execução).
        var ambiente = new Dictionary<string, string>(variaveis.Variaveis, StringComparer.Ordinal)
        {
            ["PORTAL_PASTA_DA_AUTOMACAO"] = pedido.Instalada.PastaDoPacote,
            ["PYTHONDONTWRITEBYTECODE"] = "1",
            ["PYTHONIOENCODING"] = "utf-8",
        };
        if (ConfiguracoesDasAutomacoes.ArquivoExistente(_dados, pedido.Chave) is { } configuracao)
        {
            ambiente[ConfiguracoesDasAutomacoes.VariavelDoArquivo] = configuracao;
        }

        string pastaDeDados = Path.Combine(PastasDoServico.Pasta(_dados, "dados-das-automacoes"), pedido.Chave);
        PastaDaConta.Garantir(pastaDeDados, conta.Sid);
        ambiente[Tentativa.VariavelDaPastaDeDados] = pastaDeDados;
        foreach ((string nome, string valor) in pedido.Ambiente ?? new Dictionary<string, string>())
        {
            ambiente[nome] = valor;
        }

        var argumentos = new List<string>
        {
            "-I", "-B", "-X", "utf8", "-c", TestesDeProntidao.Partida, resultado, "manutencao", pedido.Acao, pedido.Instalada.PastaDoPacote, "--json",
        };
        if (pedido.Arquivo is not null)
        {
            argumentos.AddRange(["--arquivo", pedido.Arquivo]);
        }

        if (pedido.Identidade is not null)
        {
            argumentos.AddRange(["--identidade", pedido.Identidade]);
        }

        if (pedido.NovaIdentidade is not null)
        {
            argumentos.AddRange(["--nova-identidade", pedido.NovaIdentidade]);
        }

        if (pedido.EstruturaAlvo is { } alvo)
        {
            argumentos.AddRange(["--estrutura-alvo", alvo.ToString(CultureInfo.InvariantCulture)]);
        }

        if (pedido.Substituir)
        {
            argumentos.Add("--substituir");
        }

        TimeSpan tempo = TempoDa(pedido.Acao);
        var lancamento = new PedidoDeLancamento(
            $"manutencao_{Guid.NewGuid():N}",
            pedido.Instalada.Python,
            argumentos,
            trabalho,
            ambiente,
            MemoriaMb: 4096,
            Processos: 64,
            TempoMaximoSegundos: (int)tempo.TotalSeconds,
            CapturarSaida: true,
            Janela: false);

        string? ultimaLinhaDeErro = null;
        IProcessoLancado processo;
        try
        {
            processo = await _lancador!.LancarAsync(lancamento, linha =>
            {
                if (linha.Erro && !string.IsNullOrWhiteSpace(linha.Texto))
                {
                    ultimaLinhaDeErro = mascara.Aplicar(linha.Texto.Trim());
                }
            }, cancelamento);
        }
        catch (FalhaAoLancar ex) when (SemHostDeSessao.Contains(ex.Codigo))
        {
            throw new FalhaDosDados(CodigosDosDados.SemHost, "o host de sessão saiu antes de a rotina começar", recusado: true);
        }
        catch (FalhaAoLancar ex)
        {
            _registro.Aviso("dados.rotina_nao_rodou", "o host de sessão recusou a rotina de manutenção",
                new { chave = pedido.Chave, versao = pedido.Versao, acao = pedido.Acao, codigo = ex.Codigo });
            return Falhou(CodigosDosDados.RotinaFalhou, $"a rotina não rodou: o host de sessão recusou ({ex.Codigo})");
        }

        _registro.Info("dados.rotina", "rotina de manutenção rodando",
            new { chave = pedido.Chave, versao = pedido.Versao, acao = pedido.Acao, pid = processo.Pid, tempo_s = (int)tempo.TotalSeconds });
        Termino termino;
        bool passouDoTempo = false;
        try
        {
            using (var guarda = CancellationTokenSource.CreateLinkedTokenSource(cancelamento))
            {
                Task fimDaEspera = Task.Delay(tempo + TimeSpan.FromSeconds(30), _relogio, guarda.Token);
                Task primeiro = await Task.WhenAny(processo.Terminou, fimDaEspera);
                await guarda.CancelAsync();
                if (primeiro != processo.Terminou)
                {
                    cancelamento.ThrowIfCancellationRequested();
                    passouDoTempo = true;
                    await processo.PararAsync();
                }
            }

            try
            {
                termino = await processo.Terminou.WaitAsync(TimeSpan.FromMinutes(1), _relogio, cancelamento);
            }
            catch (TimeoutException)
            {
                termino = new Termino(null, MotivoDoTermino.Parado);
                passouDoTempo = true;
            }
        }
        catch (OperationCanceledException)
        {
            await processo.PararAsync();
            throw;
        }

        if (termino.Motivo == MotivoDoTermino.HostCaiu || (termino.Motivo == MotivoDoTermino.Parado && !passouDoTempo))
        {
            throw new FalhaDosDados(CodigosDosDados.SemHost, "o host de sessão caiu durante a rotina; peça o passo de novo quando alguém entrar no Windows");
        }

        if (passouDoTempo || termino.Motivo is MotivoDoTermino.Tempo or MotivoDoTermino.Parado)
        {
            return Falhou(CodigosDosDados.RotinaFalhou, $"a rotina passou do tempo limite ({(int)tempo.TotalSeconds} s) e foi encerrada");
        }

        if (termino.Motivo is MotivoDoTermino.Memoria or MotivoDoTermino.Processos)
        {
            return Falhou(CodigosDosDados.RotinaFalhou, termino.Motivo == MotivoDoTermino.Memoria
                ? "a rotina passou do limite de memória e foi encerrada"
                : "a rotina abriu processos demais e foi encerrada");
        }

        JsonObject? saida = mascara.Aplicar(LerResultado(resultado)) as JsonObject;
        if (saida is null || P.Texto(saida, "formato") != Formato)
        {
            string codigoDeSaida = termino.CodigoDeSaida?.ToString(CultureInfo.InvariantCulture) ?? "?";
            return Falhou(CodigosDosDados.RotinaFalhou, $"a rotina terminou sem resultado {Formato} legível (código de saída {codigoDeSaida})"
                + (ultimaLinhaDeErro is null ? "" : $": {RelatorioDaImplantacao.Cortar(ultimaLinhaDeErro, 300)}"));
        }

        ResultadoDaManutencao lido = Mapear(saida);
        bool ok = termino.CodigoDeSaida == 0 && lido.Ok && P.Texto(saida, "acao") is { } acao && acao == pedido.Acao;
        if (!ok)
        {
            string codigo = lido.Codigo is { } c && CodigoValido().IsMatch(c) ? c : CodigosDosDados.RotinaFalhou;
            lido = lido with { Ok = false, Codigo = codigo };
            _registro.Aviso("dados.rotina_falhou", "a rotina de manutenção não deu certo",
                new { chave = pedido.Chave, versao = pedido.Versao, acao = pedido.Acao, codigo, codigo_de_saida = termino.CodigoDeSaida });
        }

        return lido;
    }

    /// <summary>O JSON do SDK no formato que o Agent usa: só os campos do contrato, com os limites de tamanho.</summary>
    internal static ResultadoDaManutencao Mapear(JsonObject saida)
    {
        var verificacoes = new List<VerificacaoDaManutencao>();
        foreach (JsonObject item in (saida["verificacoes"] as JsonArray ?? []).OfType<JsonObject>().Take(40))
        {
            verificacoes.Add(new VerificacaoDaManutencao(
                RelatorioDaImplantacao.Cortar(P.Texto(item, "nome") is { Length: > 0 } nome ? nome : "verificação", 120),
                item["ok"] is JsonValue v && v.TryGetValue(out bool aprovada) && aprovada,
                P.Texto(item, "detalhe") is { Length: > 0 } detalhe ? RelatorioDaImplantacao.Cortar(detalhe, 500) : null));
        }

        ArquivoDaManutencao? arquivo = null;
        if (saida["arquivo"] is JsonObject a && P.Texto(a, "caminho") is { Length: > 0 } caminho
            && a["tamanho"] is JsonValue t && t.TryGetValue(out long tamanho) && tamanho >= 0
            && P.Texto(a, "sha256") is { } sha && PedidoDeDados.Sha256Valido(sha.ToLowerInvariant()))
        {
            arquivo = new ArquivoDaManutencao(caminho, tamanho, sha.ToLowerInvariant());
        }

        string? identidade = P.Texto(saida, "identidade") is { } lida && PedidoDeDados.UuidValido(lida.ToLowerInvariant()) ? lida.ToLowerInvariant() : null;
        int? estrutura = saida["estrutura"] is JsonValue e && e.TryGetValue(out int n) && n is >= 0 and <= 100_000 ? n : null;
        return new ResultadoDaManutencao(
            saida["ok"] is JsonValue o && o.TryGetValue(out bool ok) && ok,
            P.Texto(saida, "codigo"),
            RelatorioDaImplantacao.Cortar(P.Texto(saida, "mensagem") ?? "", 500),
            identidade,
            estrutura,
            saida["dados_presentes"] is JsonValue d && d.TryGetValue(out bool presentes) && presentes,
            arquivo,
            verificacoes);
    }

    private static ResultadoDaManutencao Falhou(string codigo, string mensagem) =>
        new(false, codigo, RelatorioDaImplantacao.Cortar(mensagem, 500), null, null, false, null, []);

    private static JsonObject? LerResultado(string arquivo)
    {
        try
        {
            var info = new FileInfo(arquivo);
            if (!info.Exists || info.Length == 0 || info.Length > ResultadoMaximo)
            {
                return null;
            }

            string texto = File.ReadAllText(arquivo, Encoding.UTF8);
            var opcoes = new JsonDocumentOptions { MaxDepth = 32 };
            try
            {
                return JsonNode.Parse(texto, documentOptions: opcoes) as JsonObject;
            }
            catch (JsonException)
            {
                // Algo da rotina escreveu antes do JSON: vale do primeiro "{" no começo de uma linha até o fim.
                int comeco = texto.IndexOf("\n{", StringComparison.Ordinal) + 1;
                return comeco > 0 ? JsonNode.Parse(texto[comeco..], documentOptions: opcoes) as JsonObject : null;
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or DecoderFallbackException)
        {
            return null;
        }
    }

    [GeneratedRegex("^[A-Z][A-Z0-9_]{1,63}$")]
    private static partial Regex CodigoValido();
}
