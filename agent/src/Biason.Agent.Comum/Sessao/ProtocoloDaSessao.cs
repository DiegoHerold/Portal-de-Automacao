using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Text.Json.Serialization;

[assembly: InternalsVisibleTo("Biason.Agent.Session.Tests")]

namespace Biason.Agent.Comum.Sessao;

/// <summary>
/// O pipe entre o núcleo (servidor, no serviço) e o host de sessão (cliente, na sessão da conta que executa): uma
/// mensagem JSON por linha, em UTF-8, com no máximo <see cref="TamanhoMaximoDaLinha"/> bytes por linha.
/// </summary>
/// <remarks>
/// O host abre a conexão e manda <c>ola</c>; o núcleo responde <c>ok</c> ou <c>erro</c>. Depois o núcleo manda
/// <c>lancar</c> e <c>parar</c>; o host responde <c>lancado</c> ou <c>falhou</c>, manda <c>saida</c> (se pedida) e
/// <c>terminou</c>. Os dois mandam <c>vivo</c> a cada 15 s; 45 s sem nada derrubam a conexão.
/// </remarks>
public static class ProtocoloDaSessao
{
    /// <summary>O nome do pipe em produção (<c>\\.\pipe\PortalBiason.Sessao</c>).</summary>
    public const string NomeDoPipe = "PortalBiason.Sessao";

    public const int Versao = 1;

    public const int TamanhoMaximoDaLinha = 64 * 1024;

    /// <summary>Uma linha de saída da automação maior que isto é cortada.</summary>
    public const int TamanhoMaximoDaLinhaDeSaida = 8 * 1024;

    /// <summary>Linhas de saída por segundo, por lançamento; o que passar é descartado com um aviso.</summary>
    public const int LinhasDeSaidaPorSegundo = 200;

    public static readonly TimeSpan IntervaloDoVivo = TimeSpan.FromSeconds(15);

    public static readonly TimeSpan SilencioMaximo = TimeSpan.FromSeconds(45);

    internal static readonly JsonSerializerOptions Opcoes = CriarOpcoes();

    /// <summary>Monta a linha (sem o fim de linha) de uma mensagem.</summary>
    public static string Escrever(MensagemDaSessao mensagem)
    {
        ArgumentNullException.ThrowIfNull(mensagem);
        return JsonSerializer.Serialize(mensagem, mensagem.GetType(), Opcoes);
    }

    /// <summary>
    /// Lê uma linha. Devolve <c>null</c> para um tipo desconhecido (versão mais nova do outro lado); JSON inválido ou
    /// campo obrigatório ausente lança <see cref="JsonException"/>.
    /// </summary>
    public static MensagemDaSessao? Ler(string linha)
    {
        using JsonDocument documento = JsonDocument.Parse(linha);
        JsonElement raiz = documento.RootElement;
        if (raiz.ValueKind != JsonValueKind.Object
            || !raiz.TryGetProperty("tipo", out JsonElement tipo)
            || tipo.ValueKind != JsonValueKind.String)
        {
            throw new JsonException("mensagem sem tipo");
        }

        MensagemDaSessao? mensagem = tipo.GetString() switch
        {
            TiposDeMensagem.Ola => raiz.Deserialize<MensagemOla>(Opcoes),
            TiposDeMensagem.Ok => raiz.Deserialize<MensagemOk>(Opcoes),
            TiposDeMensagem.Erro => raiz.Deserialize<MensagemErro>(Opcoes),
            TiposDeMensagem.Lancar => raiz.Deserialize<MensagemLancar>(Opcoes),
            TiposDeMensagem.Lancado => raiz.Deserialize<MensagemLancado>(Opcoes),
            TiposDeMensagem.Falhou => raiz.Deserialize<MensagemFalhou>(Opcoes),
            TiposDeMensagem.Saida => raiz.Deserialize<MensagemSaida>(Opcoes),
            TiposDeMensagem.Parar => raiz.Deserialize<MensagemParar>(Opcoes),
            TiposDeMensagem.Terminou => raiz.Deserialize<MensagemTerminou>(Opcoes),
            TiposDeMensagem.Vivo => raiz.Deserialize<MensagemVivo>(Opcoes),
            _ => null,
        };
        return mensagem;
    }

    private static JsonSerializerOptions CriarOpcoes()
    {
        var opcoes = new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
            WriteIndented = false,
            DefaultIgnoreCondition = JsonIgnoreCondition.Never,
            RespectNullableAnnotations = true,
        };
        opcoes.Converters.Add(new JsonStringEnumConverter(JsonNamingPolicy.SnakeCaseLower, allowIntegerValues: false));
        opcoes.MakeReadOnly(populateMissingResolver: true);
        return opcoes;
    }
}

public static class TiposDeMensagem
{
    public const string Ola = "ola";
    public const string Ok = "ok";
    public const string Erro = "erro";
    public const string Lancar = "lancar";
    public const string Lancado = "lancado";
    public const string Falhou = "falhou";
    public const string Saida = "saida";
    public const string Parar = "parar";
    public const string Terminou = "terminou";
    public const string Vivo = "vivo";
}

/// <summary>Os códigos de <c>falhou</c> (lista fechada) e os que o núcleo dá quando nem chegou ao host.</summary>
public static class CodigosDeFalha
{
    /// <summary>O executável (ou o caminho real dele, depois de junções e links) está fora das pastas permitidas.</summary>
    public const string ForaDasPastasPermitidas = "FORA_DAS_PASTAS_PERMITIDAS";

    public const string ExecutavelNaoEncontrado = "EXECUTAVEL_NAO_ENCONTRADO";

    public const string FalhaAoCriar = "FALHA_AO_CRIAR";

    public const string LimiteInvalido = "LIMITE_INVALIDO";

    /// <summary>Id repetido ou inválido, argumento ou variável com caractere proibido, linha de comando longa demais.</summary>
    public const string PedidoInvalido = "PEDIDO_INVALIDO";

    public const string PastaDeTrabalhoInvalida = "PASTA_DE_TRABALHO_INVALIDA";

    /// <summary>Só do núcleo: nenhum host de sessão conectado (na sessão pedida).</summary>
    public const string SemHostDeSessao = "SEM_HOST_DE_SESSAO";

    /// <summary>Só do núcleo: o host caiu antes de responder.</summary>
    public const string HostCaiu = "HOST_CAIU";

    /// <summary>Só do núcleo: o host não respondeu a tempo.</summary>
    public const string SemResposta = "SEM_RESPOSTA";
}

public enum FluxoDeSaida
{
    Stdout,
    Stderr,
}

public enum MotivoDoTermino
{
    /// <summary>O processo principal terminou sozinho (o que sobrou da árvore é encerrado junto).</summary>
    Normal,

    /// <summary>O núcleo mandou <c>parar</c>.</summary>
    Parado,

    /// <summary>Passou do <c>tempo_maximo_s</c>.</summary>
    Tempo,

    /// <summary>Passou do limite de memória do job.</summary>
    Memoria,

    /// <summary>Tentou passar do limite de processos do job.</summary>
    Processos,

    /// <summary>Só do núcleo: o host de sessão caiu no meio (e, com ele, o job).</summary>
    HostCaiu,
}

public abstract record MensagemDaSessao
{
    [JsonPropertyOrder(-1)]
    public abstract string Tipo { get; }
}

/// <summary>host → núcleo, a primeira linha.</summary>
public sealed record MensagemOla : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Ola;

    public required int Versao { get; init; }

    public required string UsuarioSid { get; init; }

    public required int SessaoWindows { get; init; }

    public required bool Interativa { get; init; }
}

/// <summary>núcleo → host: aceito.</summary>
public sealed record MensagemOk : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Ok;
}

/// <summary>núcleo → host: recusado (a conexão fecha em seguida).</summary>
public sealed record MensagemErro : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Erro;

    public required string Motivo { get; init; }
}

public sealed record LimitesDoLancamento
{
    public required int MemoriaMb { get; init; }

    public required int Processos { get; init; }

    public required int TempoMaximoS { get; init; }
}

/// <summary>núcleo → host.</summary>
public sealed record MensagemLancar : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Lancar;

    public required string Id { get; init; }

    /// <summary>Caminho absoluto; o host confere de novo se está nas pastas permitidas.</summary>
    public required string Executavel { get; init; }

    public required IReadOnlyList<string> Argumentos { get; init; }

    public required string PastaDeTrabalho { get; init; }

    /// <summary>Somado a uma base mínima e segura; o ambiente do host nunca vai junto. Os valores nunca vão para log.</summary>
    public required IReadOnlyDictionary<string, string> Ambiente { get; init; }

    public required LimitesDoLancamento Limites { get; init; }

    public required bool CapturarSaida { get; init; }

    /// <summary>Automação de tela: o processo pode ter janela. Sem isso, sobe sem janela.</summary>
    public required bool Janela { get; init; }
}

/// <summary>host → núcleo.</summary>
public sealed record MensagemLancado : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Lancado;

    public required string Id { get; init; }

    public required int Pid { get; init; }
}

/// <summary>host → núcleo: não lançou. <see cref="Codigo"/> é um de <see cref="CodigosDeFalha"/>.</summary>
public sealed record MensagemFalhou : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Falhou;

    public required string Id { get; init; }

    public required string Codigo { get; init; }

    public required string Detalhe { get; init; }
}

/// <summary>host → núcleo: uma linha da saída (só com <c>capturar_saida</c>).</summary>
public sealed record MensagemSaida : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Saida;

    public required string Id { get; init; }

    public required FluxoDeSaida Fluxo { get; init; }

    public required string Linha { get; init; }
}

/// <summary>núcleo → host: encerra o job inteiro.</summary>
public sealed record MensagemParar : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Parar;

    public required string Id { get; init; }
}

/// <summary>host → núcleo: o job acabou (a árvore inteira).</summary>
public sealed record MensagemTerminou : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Terminou;

    public required string Id { get; init; }

    public required int? CodigoDeSaida { get; init; }

    public required MotivoDoTermino Motivo { get; init; }
}

/// <summary>Os dois lados, a cada 15 s.</summary>
public sealed record MensagemVivo : MensagemDaSessao
{
    public override string Tipo => TiposDeMensagem.Vivo;
}
