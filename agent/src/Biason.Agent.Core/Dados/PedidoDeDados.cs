using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Comum;
using Biason.Agent.Confianca;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Dados;

/// <summary>O conjunto de dados do pedido (<c>pedido.schema.json</c>, <c>$defs/conjunto</c>).</summary>
public sealed record ConjuntoDoPedido(string Id, string Identidade, string Tipo, string? Tecnologia, int? Estrutura);

/// <summary>De onde vêm os dados de <c>restaurar</c> e <c>testar_backup</c>.</summary>
/// <param name="Tamanho"><c>envio</c> (ADR-075): os bytes do arquivo (limite do download e conferência do espaço livre).</param>
/// <param name="Nome"><c>envio</c>: o nome do arquivo que a pessoa escolheu (só para mensagens; nunca vai ao registro).</param>
public sealed record OrigemDoPedido(string Tipo, string? Id, string? Caminho, string? Sha256, long? Tamanho = null, string? Nome = null);

/// <summary>O que o Portal autorizou para a transferência (<c>$defs/transferencia</c>). O token nunca vai ao registro.</summary>
public sealed record TransferenciaDoPedido(
    string Token,
    DateTimeOffset Validade,
    IReadOnlyList<string> Enderecos,
    int? Porta,
    string? Impressao,
    long? Tamanho,
    string? Sha256)
{
    /// <summary>Sem o token: o que pode ir ao registro e às mensagens de erro.</summary>
    public override string ToString() => $"transferencia(validade={Tempo.Formatar(Validade)}, porta={Porta}, enderecos={Enderecos.Count})";
}

/// <summary>
/// <c>agent.dados.pedido</c> (<c>contracts/dados/v1/pedido.schema.json</c>), conferido como o schema pede: campos
/// obrigatórios, formatos, enumerações e nada além do previsto. Os argumentos de cada ação são conferidos também
/// (<see cref="ConferirArgumentos"/>): sem eles o passo é recusado com <c>DADOS_PEDIDO_INVALIDO</c>.
/// </summary>
public sealed partial record PedidoDeDados(
    string OperacaoId,
    string Passo,
    string Acao,
    string Chave,
    string Versao,
    ConjuntoDoPedido Conjunto,
    OrigemDoPedido? Origem,
    bool Substituir,
    string? NovaIdentidade,
    int? EstruturaAlvo,
    string? Motivo,
    string? Local,
    int? AguardarExecucoesS,
    TransferenciaDoPedido? Transferencia)
{
    public static readonly IReadOnlySet<string> Acoes = new HashSet<string>(StringComparer.Ordinal)
    {
        "validar", "inicializar", "backup", "testar_backup", "restaurar", "migrar", "exportar", "receber", "bloquear",
        "desbloquear", "diagnosticar", "descartar",
    };

    public static readonly IReadOnlySet<string> TiposDeConjunto = new HashSet<string>(StringComparer.Ordinal)
    {
        "arquivos", "banco_local", "banco_compartilhado", "banco_externo",
    };

    public static readonly IReadOnlySet<string> Tecnologias = new HashSet<string>(StringComparer.Ordinal)
    {
        "sqlite", "postgresql", "mysql", "mariadb", "sqlserver", "arquivos", "outro",
    };

    /// <summary>Os motivos de bloqueio do contrato (<c>resultado.bloqueio</c> e <c>dados.bloqueio</c> do estado desejado).</summary>
    public static readonly IReadOnlySet<string> MotivosDeBloqueio = new HashSet<string>(StringComparer.Ordinal)
    {
        "transferencia", "migracao", "transferido", "manutencao",
    };

    private static readonly HashSet<string> CamposDoPedido = new(StringComparer.Ordinal)
    {
        "operacao_id", "passo", "acao", "chave", "versao", "conjunto", "argumentos",
    };

    private static readonly HashSet<string> CamposDoConjunto = new(StringComparer.Ordinal) { "id", "identidade", "tipo", "tecnologia", "estrutura" };

    private static readonly HashSet<string> CamposDosArgumentos = new(StringComparer.Ordinal)
    {
        "origem", "substituir", "nova_identidade", "estrutura_alvo", "motivo", "local", "aguardar_execucoes_s", "transferencia",
    };

    private static readonly HashSet<string> CamposDaOrigem = new(StringComparer.Ordinal) { "tipo", "id", "caminho", "sha256", "tamanho", "nome" };

    private static readonly HashSet<string> CamposDaTransferencia = new(StringComparer.Ordinal)
    {
        "token", "validade", "enderecos", "porta", "impressao", "tamanho", "sha256",
    };

    /// <summary>Os campos que identificam o passo (para o andamento), mesmo de um pedido que não passa na conferência.</summary>
    public static (string OperacaoId, string Passo, string Acao, string Chave, string ConjuntoId)? Identificacao(JsonObject? payload)
    {
        if (P.Texto(payload, "operacao_id") is { } operacao && IdValido(operacao)
            && P.Texto(payload, "passo") is { } passo && IdValido(passo)
            && P.Texto(payload, "acao") is { } acao && Acoes.Contains(acao)
            && P.Texto(payload, "chave") is { } chave && ChaveValida(chave)
            && P.Texto(payload?["conjunto"], "id") is { } conjunto && IdValido(conjunto))
        {
            return (operacao, passo, acao, chave, conjunto);
        }

        return null;
    }

    /// <summary>O pedido conferido; <c>null</c> com o motivo quando algo está fora do contrato.</summary>
    public static PedidoDeDados? Ler(JsonObject? payload, out string motivo)
    {
        motivo = "";
        if (payload is null)
        {
            motivo = "pedido sem payload";
            return null;
        }

        if (payload.Select(p => p.Key).FirstOrDefault(c => !CamposDoPedido.Contains(c)) is { } aMais)
        {
            motivo = $"campo fora do contrato: {aMais}";
            return null;
        }

        if (Identificacao(payload) is not { } id)
        {
            motivo = "operacao_id, passo, acao, chave ou conjunto.id fora do formato";
            return null;
        }

        string? versao = P.Texto(payload, "versao");
        if (!VersaoSemVer.EhValida(versao) || versao!.Length > 64)
        {
            motivo = "versao fora do formato";
            return null;
        }

        if (payload["conjunto"] is not JsonObject conjunto || conjunto.Select(p => p.Key).Any(c => !CamposDoConjunto.Contains(c)))
        {
            motivo = "conjunto fora do formato";
            return null;
        }

        string? identidade = P.Texto(conjunto, "identidade");
        string? tipo = P.Texto(conjunto, "tipo");
        string? tecnologia = P.Texto(conjunto, "tecnologia");
        if (identidade is null || !Uuid().IsMatch(identidade) || tipo is null || !TiposDeConjunto.Contains(tipo)
            || (conjunto.ContainsKey("tecnologia") && (tecnologia is null || !Tecnologias.Contains(tecnologia)))
            || !InteiroOuNulo(conjunto, "estrutura", 0, 100_000, out int? estrutura))
        {
            motivo = "conjunto: identidade, tipo, tecnologia ou estrutura fora do formato";
            return null;
        }

        var lido = new ConjuntoDoPedido(id.ConjuntoId, identidade, tipo, tecnologia, estrutura);
        JsonObject argumentos = payload["argumentos"] as JsonObject ?? new JsonObject();
        if (payload.ContainsKey("argumentos") && payload["argumentos"] is not JsonObject)
        {
            motivo = "argumentos fora do formato";
            return null;
        }

        if (argumentos.Select(p => p.Key).FirstOrDefault(c => !CamposDosArgumentos.Contains(c)) is { } argumentoAMais)
        {
            motivo = $"argumento fora do contrato: {argumentoAMais}";
            return null;
        }

        OrigemDoPedido? origem = null;
        if (argumentos.ContainsKey("origem"))
        {
            long tamanhoDaOrigem = 0;
            if (argumentos["origem"] is not JsonObject o || o.Select(p => p.Key).Any(c => !CamposDaOrigem.Contains(c))
                || P.Texto(o, "tipo") is not ("backup" or "transferencia" or "caminho" or "envio")
                || (o.ContainsKey("id") && !IdValido(P.Texto(o, "id")))
                || (o.ContainsKey("caminho") && P.Texto(o, "caminho") is not { Length: >= 3 and <= 400 })
                || (o.ContainsKey("sha256") && !Sha256Valido(P.Texto(o, "sha256")))
                || (o.ContainsKey("tamanho") && (!Inteiro(o["tamanho"], out tamanhoDaOrigem) || tamanhoDaOrigem < 1))
                || (o.ContainsKey("nome") && P.Texto(o, "nome") is not { Length: >= 1 and <= 200 }))
            {
                motivo = "origem fora do formato";
                return null;
            }

            // envio (ADR-075): o Agent baixa do Portal e confere; sem id, sha256 e tamanho não há o que baixar nem conferir.
            if (P.Texto(o, "tipo") == "envio" && (!o.ContainsKey("id") || !o.ContainsKey("sha256") || !o.ContainsKey("tamanho")))
            {
                motivo = "origem envio sem id, sha256 ou tamanho";
                return null;
            }

            origem = new OrigemDoPedido(P.Texto(o, "tipo")!, P.Texto(o, "id"), P.Texto(o, "caminho"), P.Texto(o, "sha256"),
                o.ContainsKey("tamanho") ? tamanhoDaOrigem : null, P.Texto(o, "nome"));
        }

        if (!Booleano(argumentos, "substituir", out bool substituir)
            || (argumentos.ContainsKey("nova_identidade") && !UuidValido(P.Texto(argumentos, "nova_identidade")))
            || !InteiroOuNulo(argumentos, "estrutura_alvo", 0, 100_000, out int? estruturaAlvo, permitirNulo: false)
            || (argumentos.ContainsKey("motivo") && P.Texto(argumentos, "motivo") is not { Length: <= 500 })
            || (argumentos.ContainsKey("local") && P.Texto(argumentos, "local") is not { Length: >= 3 and <= 400 })
            || !InteiroOuNulo(argumentos, "aguardar_execucoes_s", 0, 3600, out int? aguardar, permitirNulo: false))
        {
            motivo = "argumentos fora do formato";
            return null;
        }

        TransferenciaDoPedido? transferencia = null;
        if (argumentos.ContainsKey("transferencia"))
        {
            transferencia = LerTransferencia(argumentos["transferencia"], out motivo);
            if (transferencia is null)
            {
                return null;
            }
        }

        return new PedidoDeDados(id.OperacaoId, id.Passo, id.Acao, id.Chave, versao, lido, origem, substituir,
            P.Texto(argumentos, "nova_identidade"), estruturaAlvo, P.Texto(argumentos, "motivo"), P.Texto(argumentos, "local"), aguardar,
            transferencia);
    }

    /// <summary>
    /// O que cada ação precisa nos argumentos (o schema deixa tudo opcional): <c>null</c> se está bom, senão o motivo.
    /// </summary>
    public string? ConferirArgumentos()
    {
        switch (Acao)
        {
            case "restaurar":
            case "testar_backup":
                if (Origem is null)
                {
                    return "falta origem";
                }

                if (Origem.Tipo == "backup" && Origem.Id is null)
                {
                    return "origem backup sem id";
                }

                if (Origem.Tipo == "caminho" && (Origem.Caminho is null || !CaminhoAbsoluto(Origem.Caminho)))
                {
                    return "origem caminho sem um caminho absoluto";
                }

                break;
            case "exportar":
                if (Transferencia is null)
                {
                    return "exportar sem transferencia (token e validade)";
                }

                break;
            case "receber":
                if (Transferencia is not { Enderecos.Count: > 0, Porta: not null, Impressao: not null })
                {
                    return "receber sem transferencia completa (enderecos, porta, impressao, token e validade)";
                }

                break;
            case "backup":
                if (Local is not null && !CaminhoAbsoluto(Local))
                {
                    return "local precisa ser um caminho absoluto (pasta de rede ou de outra unidade)";
                }

                break;
        }

        return null;
    }

    /// <summary>Caminho absoluto, de unidade (<c>D:\...</c>) ou de rede (<c>\\servidor\pasta</c>), sem <c>..</c>.</summary>
    public static bool CaminhoAbsoluto(string caminho)
    {
        if (caminho.Contains('\0') || caminho.Split('\\', '/').Any(parte => parte == ".."))
        {
            return false;
        }

        return (caminho.Length >= 3 && char.IsAsciiLetter(caminho[0]) && caminho[1] == ':' && caminho[2] is '\\' or '/')
               || (caminho.StartsWith(@"\\", StringComparison.Ordinal) && caminho.Length > 4 && !caminho.StartsWith(@"\\?\", StringComparison.Ordinal)
                   && !caminho.StartsWith(@"\\.\", StringComparison.Ordinal));
    }

    public static bool IdValido(string? id) => id is not null && FormatoDoId().IsMatch(id);

    public static bool ChaveValida(string? chave) => chave is { Length: <= 100 } && FormatoDaChave().IsMatch(chave);

    public static bool Sha256Valido(string? sha) => sha is not null && FormatoDoSha256().IsMatch(sha);

    public static bool UuidValido(string? texto) => texto is not null && Uuid().IsMatch(texto);

    private static TransferenciaDoPedido? LerTransferencia(JsonNode? no, out string motivo)
    {
        motivo = "transferencia fora do formato";
        if (no is not JsonObject t || t.Select(p => p.Key).Any(c => !CamposDaTransferencia.Contains(c)))
        {
            return null;
        }

        if (P.Texto(t, "token") is not { } token || !FormatoDoToken().IsMatch(token)
            || P.Texto(t, "validade") is not { Length: <= 40 } textoDaValidade || Tempo.Ler(textoDaValidade) is not { } validade)
        {
            motivo = "transferencia sem token ou validade no formato";
            return null;
        }

        var enderecos = new List<string>();
        if (t.ContainsKey("enderecos"))
        {
            if (t["enderecos"] is not JsonArray lista || lista.Count is < 1 or > 8)
            {
                return null;
            }

            foreach (JsonNode? item in lista)
            {
                if (item is not JsonValue v || !v.TryGetValue(out string? endereco) || endereco.Length is < 2 or > 255)
                {
                    return null;
                }

                enderecos.Add(endereco);
            }
        }

        if (!InteiroOuNulo(t, "porta", 1, 65535, out int? porta, permitirNulo: false)
            || (t.ContainsKey("impressao") && !Sha256Valido(P.Texto(t, "impressao")))
            || (t.ContainsKey("sha256") && !Sha256Valido(P.Texto(t, "sha256"))))
        {
            return null;
        }

        long? tamanho = null;
        if (t.ContainsKey("tamanho"))
        {
            if (!Inteiro(t["tamanho"], out long lido) || lido < 0)
            {
                return null;
            }

            tamanho = lido;
        }

        return new TransferenciaDoPedido(token, validade, enderecos, porta, P.Texto(t, "impressao"), tamanho, P.Texto(t, "sha256"));
    }

    private static bool Booleano(JsonObject objeto, string campo, out bool valor)
    {
        valor = false;
        if (!objeto.ContainsKey(campo))
        {
            return true;
        }

        return objeto[campo] is JsonValue v && v.TryGetValue(out valor);
    }

    private static bool InteiroOuNulo(JsonObject objeto, string campo, int minimo, int maximo, out int? valor, bool permitirNulo = true)
    {
        valor = null;
        if (!objeto.ContainsKey(campo))
        {
            return true;
        }

        JsonNode? no = objeto[campo];
        if (no is null)
        {
            return permitirNulo;
        }

        if (!Inteiro(no, out long numero)
            || numero < minimo || numero > maximo)
        {
            return false;
        }

        valor = (int)numero;
        return true;
    }

    /// <summary>Um inteiro do JSON, lido do texto ou montado na memória (o <c>TryGetValue&lt;long&gt;</c> não converte um <c>int</c>).</summary>
    internal static bool Inteiro(JsonNode? no, out long valor)
    {
        valor = 0;
        return no is JsonValue v && v.GetValueKind() == System.Text.Json.JsonValueKind.Number
               && long.TryParse(v.ToJsonString(), System.Globalization.NumberStyles.AllowLeadingSign, System.Globalization.CultureInfo.InvariantCulture, out valor);
    }

    [GeneratedRegex("^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
    private static partial Regex FormatoDoId();

    [GeneratedRegex("^[a-z][a-z0-9]*([._-][a-z0-9]+)*$")]
    private static partial Regex FormatoDaChave();

    [GeneratedRegex("^[a-f0-9]{64}$")]
    private static partial Regex FormatoDoSha256();

    [GeneratedRegex("^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")]
    private static partial Regex Uuid();

    [GeneratedRegex("^[A-Za-z0-9_-]{43}$")]
    private static partial Regex FormatoDoToken();
}
