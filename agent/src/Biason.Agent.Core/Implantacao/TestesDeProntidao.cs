using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Comum;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Implantacao;

public enum ResultadoDaProntidao
{
    /// <summary>Todos os obrigatórios aprovados.</summary>
    Aprovada,

    /// <summary>Algum obrigatório reprovado ou não verificável, sem resultado legível, ou passou do tempo.</summary>
    Reprovada,

    /// <summary>Os testes nem rodaram (o host recusou o lançamento).</summary>
    NaoRodou,

    /// <summary>Ninguém entrou no Windows com a conta que executa (ou o host caiu no meio): roda quando o host voltar.</summary>
    SemHost,
}

/// <summary>Uma rodada dos testes: o resultado, o bloco <c>testes</c> do relatório e o resumo para a etapa.</summary>
public sealed record RodadaDaProntidao(ResultadoDaProntidao Resultado, JsonObject Testes, string Detalhe);

/// <summary>
/// Fase 4, etapa <c>testes</c>: <c>python -m portal_automacoes prontidao &lt;pasta da versão&gt; --json --configuracao
/// &lt;arquivo&gt; --evidencias &lt;pasta&gt;</c> no venv da versão, lançado pelo host de sessão na conta que executa (sem janela,
/// com tempo limite e a árvore encerrada no fim). A instalação nunca roda a automação: só o comando de prontidão do SDK.
/// <para>
/// A saída padrão do SDK vai para um arquivo (<c>resultado.json</c>), não pelo pipe do host: o host corta a saída por
/// linha e por segundo, e o JSON chegaria partido. Aprovada só com código 0, <c>pronto</c> e todo obrigatório
/// <c>aprovado</c>; qualquer outra coisa (inclusive resultado ilegível) é reprovada. Nunca se simula aprovação.
/// </para>
/// </summary>
public sealed class TestesDeProntidao
{
    /// <summary>O tempo da rodada é o que os testes declaram mais esta folga, entre <see cref="TempoMinimo"/> e <see cref="TempoMaximo"/>.</summary>
    public static readonly TimeSpan Folga = TimeSpan.FromMinutes(2);

    public static readonly TimeSpan TempoMinimo = TimeSpan.FromMinutes(5);

    public static readonly TimeSpan TempoMaximo = TimeSpan.FromHours(1);

    /// <summary>
    /// <c>python -I -B -X utf8 -c &lt;isto&gt; &lt;resultado.json&gt; prontidao ...</c>: o mesmo que <c>-m portal_automacoes</c>,
    /// com a saída padrão no arquivo (e o código de saída do SDK).
    /// </summary>
    public const string Partida =
        "import atexit, runpy, sys; s = open(sys.argv[1], 'w', encoding='utf-8'); atexit.register(s.close); sys.stdout = s; "
        + "sys.argv = ['portal_automacoes'] + sys.argv[2:]; runpy.run_module('portal_automacoes', run_name='__main__', alter_sys=True)";

    private const int ResultadoMaximo = 4 * 1024 * 1024;

    private static readonly HashSet<string> SemHostDeSessao = new(StringComparer.Ordinal) { "SEM_HOST_DE_SESSAO", "HOST_CAIU", "SEM_RESPOSTA" };

    private readonly ILancador? _lancador;
    private readonly string _dados;
    private readonly Registro _registro;
    private readonly TimeProvider _relogio;

    /// <param name="lancador"><c>null</c>: sem host de sessão (os testes esperam).</param>
    public TestesDeProntidao(ILancador? lancador, string pastaDeDados, Registro registro, TimeProvider relogio)
    {
        _lancador = lancador;
        _dados = pastaDeDados;
        _registro = registro;
        _relogio = relogio;
    }

    /// <summary>Há uma conta que executa conectada (alguém entrou no Windows com ela).</summary>
    public bool HostConectado => _lancador?.Conta is not null;

    /// <summary>A pasta dos testes da versão (evidências e resultado ficam até a próxima rodada).</summary>
    public string PastaDaVersao(string chave, string versao) =>
        Path.Combine(_dados, "execucoes", "prontidao-" + Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes($"{chave}/{versao}")))[..12]);

    public static TimeSpan TempoDaRodada(DescricaoDaVersao descricao)
    {
        ArgumentNullException.ThrowIfNull(descricao);
        TimeSpan tempo = TimeSpan.FromSeconds(descricao.SegundosDosTestes) + Folga;
        return tempo < TempoMinimo ? TempoMinimo : tempo > TempoMaximo ? TempoMaximo : tempo;
    }

    /// <param name="pastaDeDados">A pasta de dados persistente da automação (a mesma da execução; Agent 0.5.0).</param>
    public async Task<RodadaDaProntidao> RodarAsync(string chave, string versao, string python, string pastaDoPacote, string arquivoDaConfiguracao,
        DescricaoDaVersao descricao, CancellationToken cancelamento, string? pastaDeDados = null, ValoresDoAmbiente? variaveis = null,
        IReadOnlyDictionary<string, string>? ambienteDosDados = null)
    {
        if (_lancador?.Conta is not { } conta)
        {
            return SemHost("esperando alguém entrar no Windows com a conta que executa para rodar os testes");
        }

        string raiz = PastaDaVersao(chave, versao);
        string trabalho = Path.Combine(raiz, "trabalho");
        string evidencias = Path.Combine(raiz, "evidencias");
        string resultado = Path.Combine(raiz, "resultado.json");
        PastaDaConta.Criar(raiz, conta.Sid);
        Directory.CreateDirectory(trabalho);
        Directory.CreateDirectory(evidencias);
        // Agent 0.5.0: as variáveis que a automação lê (as mesmas da execução, pedidas ao Portal agora); as da plataforma
        // vêm depois e valem por cima. O que sai do processo passa pela máscara dos valores sensíveis.
        var mascara = new Execucao.Mascara();
        mascara.Adicionar((variaveis ?? ValoresDoAmbiente.Vazio).ParaMascarar);
        var ambiente = new Dictionary<string, string>((variaveis ?? ValoresDoAmbiente.Vazio).Variaveis, StringComparer.Ordinal)
        {
            [ConfiguracoesDasAutomacoes.VariavelDoArquivo] = arquivoDaConfiguracao,
            ["PORTAL_PASTA_DA_AUTOMACAO"] = pastaDoPacote,
            ["PYTHONDONTWRITEBYTECODE"] = "1",
            ["PYTHONIOENCODING"] = "utf-8",
        };
        if (pastaDeDados is not null)
        {
            PastaDaConta.Garantir(pastaDeDados, conta.Sid);
            ambiente[Execucao.Tentativa.VariavelDaPastaDeDados] = pastaDeDados;
        }

        // Agent 0.5.0 (contracts/dados/v1): a identidade e a estrutura dos dados, como na execução.
        foreach ((string nome, string valor) in ambienteDosDados ?? new Dictionary<string, string>())
        {
            ambiente[nome] = valor;
        }

        TimeSpan tempo = TempoDaRodada(descricao);
        var pedido = new PedidoDeLancamento(
            $"prontidao_{Guid.NewGuid():N}",
            python,
            ["-I", "-B", "-X", "utf8", "-c", Partida, resultado, "prontidao", pastaDoPacote, "--json", "--configuracao", arquivoDaConfiguracao,
             "--evidencias", evidencias],
            trabalho,
            ambiente,
            MemoriaMb: 2048,
            Processos: 64,
            TempoMaximoSegundos: (int)tempo.TotalSeconds,
            CapturarSaida: true,
            Janela: false);

        // Do erro padrão, só a última linha (vai no detalhe ao Portal, nunca no registro).
        string? ultimaLinhaDeErro = null;
        long inicio = _relogio.GetTimestamp();
        IProcessoLancado processo;
        try
        {
            processo = await _lancador.LancarAsync(pedido, linha =>
            {
                if (linha.Erro && !string.IsNullOrWhiteSpace(linha.Texto))
                {
                    ultimaLinhaDeErro = mascara.Aplicar(linha.Texto.Trim());
                }
            }, cancelamento);
        }
        catch (FalhaAoLancar ex) when (SemHostDeSessao.Contains(ex.Codigo))
        {
            return SemHost("o host de sessão saiu antes de os testes começarem; roda quando alguém entrar no Windows de novo");
        }
        catch (FalhaAoLancar ex)
        {
            _registro.Aviso("implantacao.testes_nao_rodaram", "o host de sessão recusou os testes de prontidão", new { chave, versao, codigo = ex.Codigo });
            return new RodadaDaProntidao(ResultadoDaProntidao.NaoRodou, Bloco(pronto: false, $"os testes não rodaram: {ex.Codigo}"),
                $"os testes não rodaram: o host de sessão recusou ({ex.Codigo})");
        }

        _registro.Info("implantacao.testes", "testes de prontidão rodando", new { chave, versao, pid = processo.Pid, tempo_s = (int)tempo.TotalSeconds });
        Termino termino;
        bool passouDoTempo = false;
        try
        {
            // O host encerra a árvore no tempo; isto é só a garantia, se o host não encerrar.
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
                termino = new Termino(null, MotivoDoTermino.Parado); // nem parado o host respondeu: conta como tempo esgotado
                passouDoTempo = true;
            }
        }
        catch (OperationCanceledException)
        {
            // O núcleo está parando: a árvore inteira sai junto, e a próxima partida roda de novo.
            await processo.PararAsync();
            throw;
        }

        long duracao = (long)_relogio.GetElapsedTime(inicio).TotalMilliseconds;
        Apagar(trabalho);
        if (termino.Motivo == MotivoDoTermino.HostCaiu || (termino.Motivo == MotivoDoTermino.Parado && !passouDoTempo))
        {
            return SemHost("o host de sessão caiu durante os testes; roda de novo quando alguém entrar no Windows");
        }

        if (passouDoTempo || termino.Motivo is MotivoDoTermino.Tempo or MotivoDoTermino.Parado)
        {
            string detalhe = $"os testes passaram do tempo limite ({(int)tempo.TotalSeconds} s) e foram encerrados";
            return Reprovada(Bloco(pronto: false, detalhe, duracao), detalhe);
        }

        if (termino.Motivo is MotivoDoTermino.Memoria or MotivoDoTermino.Processos)
        {
            string detalhe = termino.Motivo == MotivoDoTermino.Memoria
                ? "os testes passaram do limite de memória e foram encerrados"
                : "os testes abriram processos demais e foram encerrados";
            return Reprovada(Bloco(pronto: false, detalhe, duracao), detalhe);
        }

        JsonObject? saida = mascara.Aplicar(LerResultado(resultado)) as JsonObject;
        if (mascara.Quantos > 0)
        {
            // O resultado fica na máquina até a próxima rodada (diagnóstico): sem o valor sensível que a automação imprimiu.
            Mascarar(resultado, saida);
        }
        if (saida is null)
        {
            string detalhe = $"os testes terminaram sem resultado legível (código de saída {termino.CodigoDeSaida?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "?"})"
                + (ultimaLinhaDeErro is null ? "" : $": {RelatorioDaImplantacao.Cortar(ultimaLinhaDeErro, 300)}");
            return Reprovada(Bloco(pronto: false, detalhe, duracao), detalhe);
        }

        (JsonObject testes, int obrigatorios, int falhos, int total) = Mapear(saida, duracao);
        bool aprovada = termino.CodigoDeSaida == 0 && testes["pronto"]?.GetValue<bool>() == true && total > 0 && falhos == 0;
        if (!aprovada)
        {
            testes["pronto"] = false;
            string detalhe = total == 0
                ? "os testes não devolveram nenhum resultado"
                : falhos > 0
                    ? $"{falhos} de {obrigatorios} obrigatórios não aprovados"
                    : $"o SDK não confirmou a prontidão (código de saída {termino.CodigoDeSaida?.ToString(System.Globalization.CultureInfo.InvariantCulture) ?? "?"})";
            return Reprovada(testes, detalhe);
        }

        return new RodadaDaProntidao(ResultadoDaProntidao.Aprovada, testes, $"{total} testes, {obrigatorios} obrigatórios aprovados");
    }

    /// <summary>
    /// O JSON do SDK (<c>portal_automacoes/prontidao.py</c>, <c>rodar()</c>) no formato do contrato: só os campos dele, com os
    /// limites de tamanho; as evidências só com o rótulo e o nome do arquivo; a saída do processo fica de fora.
    /// </summary>
    internal static (JsonObject Testes, int Obrigatorios, int Falhos, int Total) Mapear(JsonObject saida, long duracaoMedida)
    {
        var itens = new JsonArray();
        int obrigatorios = 0, falhos = 0, total = 0;
        foreach (JsonObject teste in (saida["testes"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            total++;
            string chave = Texto(teste["chave"]) is { Length: > 0 } c ? c : $"teste_{total}";
            bool obrigatorio = teste["obrigatorio"] is not JsonValue o || !o.TryGetValue(out bool sim) || sim; // na dúvida, obrigatório
            string situacao = Texto(teste["situacao"]) is { } s && s is "aprovado" or "reprovado" or "nao_verificavel" ? s : "reprovado";
            if (obrigatorio)
            {
                obrigatorios++;
                if (situacao != "aprovado")
                {
                    falhos++;
                }
            }

            if (itens.Count >= 60)
            {
                continue;
            }

            var item = new JsonObject
            {
                ["chave"] = RelatorioDaImplantacao.Cortar(chave, 120),
                ["nome"] = RelatorioDaImplantacao.Cortar(Texto(teste["nome"]) is { Length: > 0 } nome ? nome : chave, 200),
                ["origem"] = Texto(teste["origem"]) == "padrao" ? "padrao" : "automacao",
                ["obrigatorio"] = obrigatorio,
                ["situacao"] = situacao,
            };
            if (Inteiro(teste["duracao_ms"]) is { } duracao)
            {
                item["duracao_ms"] = duracao;
            }

            foreach ((string campo, int maximo) in new[] { ("descricao", 500), ("esperado", 500), ("obtido", 500), ("erro", 2000) })
            {
                if (Texto(teste[campo]) is { Length: > 0 } texto)
                {
                    item[campo] = RelatorioDaImplantacao.Cortar(texto, maximo);
                }
            }

            if (teste["mensagens"] is JsonArray mensagens)
            {
                var lista = new JsonArray(mensagens.Select(Texto).OfType<string>().Take(20)
                    .Select(m => (JsonNode?)RelatorioDaImplantacao.Cortar(m, 500)).ToArray());
                if (lista.Count > 0)
                {
                    item["mensagens"] = lista;
                }
            }

            if (teste["evidencias"] is JsonArray provas)
            {
                var lista = new JsonArray();
                foreach (JsonObject prova in provas.OfType<JsonObject>().Take(10))
                {
                    var evidencia = new JsonObject { ["rotulo"] = RelatorioDaImplantacao.Cortar(Texto(prova["rotulo"]) ?? "evidência", 120) };
                    if (Texto(prova["arquivo"]) is { Length: > 0 } arquivo)
                    {
                        evidencia["arquivo"] = RelatorioDaImplantacao.Cortar(Path.GetFileName(arquivo.Replace('/', '\\')), 200);
                    }

                    lista.Add(evidencia);
                }

                if (lista.Count > 0)
                {
                    item["evidencias"] = lista;
                }
            }

            itens.Add(item);
        }

        var testes = Bloco(saida["pronto"] is JsonValue p && p.TryGetValue(out bool pronto) && pronto,
            Texto(saida["resumo"]) ?? "", Inteiro(saida["duracao_ms"]) ?? duracaoMedida);
        if (Texto(saida["sdk"]) is { Length: > 0 } sdk)
        {
            testes["sdk"] = RelatorioDaImplantacao.Cortar(sdk, 40);
        }

        if (Texto(saida["python"]) is { Length: > 0 } versaoDoPython)
        {
            testes["python"] = RelatorioDaImplantacao.Cortar(versaoDoPython, 20);
        }

        testes["itens"] = itens;
        return (testes, obrigatorios, falhos, total);
    }

    /// <summary>O bloco <c>testes</c> de uma versão sem testes de prontidão (nunca conta como aprovada).</summary>
    public static JsonObject NaoAplicavel(string motivo) =>
        new() { ["aplicavel"] = false, ["motivo"] = RelatorioDaImplantacao.Cortar(motivo, 300) };

    private static JsonObject Bloco(bool pronto, string resumo, long? duracao = null)
    {
        var bloco = new JsonObject { ["aplicavel"] = true, ["pronto"] = pronto };
        if (resumo.Length > 0)
        {
            bloco["resumo"] = RelatorioDaImplantacao.Cortar(resumo, 500);
        }

        if (duracao is { } ms)
        {
            bloco["duracao_ms"] = Math.Max(0, ms);
        }

        return bloco;
    }

    private static RodadaDaProntidao SemHost(string detalhe) =>
        new(ResultadoDaProntidao.SemHost, new JsonObject { ["aplicavel"] = true }, detalhe);

    private static RodadaDaProntidao Reprovada(JsonObject testes, string detalhe) => new(ResultadoDaProntidao.Reprovada, testes, detalhe);

    /// <summary>O arquivo que o SDK escreveu (pela conta que executa: lido com limite de tamanho e de profundidade).</summary>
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
            var opcoes = new JsonDocumentOptions { MaxDepth = 64 };
            try
            {
                return JsonNode.Parse(texto, documentOptions: opcoes) as JsonObject;
            }
            catch (JsonException)
            {
                // Algo do teste escreveu antes do JSON: vale do primeiro "{" no começo de uma linha até o fim.
                int comeco = texto.StartsWith('{') ? 0 : texto.IndexOf("\n{", StringComparison.Ordinal) + 1;
                return comeco > 0 ? JsonNode.Parse(texto[comeco..], documentOptions: opcoes) as JsonObject : null;
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException or DecoderFallbackException)
        {
            return null;
        }
    }

    /// <summary>
    /// Regrava o resultado com o JSON já mascarado (os valores podem estar escapados no texto original: só o JSON lido é
    /// seguro). Sem JSON legível, o arquivo sai: melhor sem diagnóstico do que com a senha em disco.
    /// </summary>
    private static void Mascarar(string arquivo, JsonObject? mascarado)
    {
        try
        {
            if (mascarado is null)
            {
                File.Delete(arquivo);
                return;
            }

            ArquivoAtomico.GravarTexto(arquivo, mascarado.ToJsonString());
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            try
            {
                File.Delete(arquivo);
            }
            catch (Exception ex2) when (ex2 is IOException or UnauthorizedAccessException)
            {
                // A próxima rodada recria a pasta da versão.
            }
        }
    }

    private static void Apagar(string pasta)
    {
        try
        {
            if (Directory.Exists(pasta))
            {
                Directory.Delete(pasta, recursive: true);
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Fica para a próxima rodada (que recria a pasta inteira).
        }
    }

    private static string? Texto(JsonNode? valor) => valor switch
    {
        JsonValue simples when simples.TryGetValue(out string? texto) => texto,
        null => null,
        _ when valor.GetValueKind() is JsonValueKind.Null => null,
        _ => valor.ToJsonString(),
    };

    private static long? Inteiro(JsonNode? valor) =>
        valor is JsonValue simples && simples.TryGetValue(out double numero) && numero >= 0 && numero < long.MaxValue ? (long)numero : null;
}
