using System.Globalization;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Execucao;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Implantacao;

/// <summary>Um campo de <c>configuracao</c> do automation.yaml (<c>contracts/manifests/automation-manifest.schema.json</c>, <c>$defs/campo</c>).</summary>
/// <param name="TemPadrao">O <c>padrao</c> tem valor (nem nulo, nem texto vazio: a mesma regra do SDK).</param>
public sealed record CampoDaConfiguracao(string Chave, string Rotulo, bool Obrigatorio, bool TemPadrao);

/// <summary>
/// Fase 4: a descrição da versão que o Portal põe no pacote assinado, em <c>.portal/automacao.json</c> (o automation.yaml
/// já interpretado, em JSON). Está nos <c>arquivos</c> do manifesto assinado: o conteúdo já foi conferido pelo SHA-256
/// como qualquer arquivo. Daqui saem os campos da configuração, o contrato (<c>schema_version</c>) e os testes de
/// prontidão. Pacote publicado antes dela: <see cref="Ler"/> devolve <c>null</c> (sem campos conhecidos e sem testes).
/// </summary>
public sealed record DescricaoDaVersao(
    IReadOnlyList<CampoDaConfiguracao> Campos,
    string? Contrato,
    bool DeclaraProntidao,
    IReadOnlyList<int> TemposDosTestes)
{
    public const string Caminho = ".portal/automacao.json";

    /// <summary>Os testes do padrão do SDK (até seis) têm 60 s cada; os da automação, o <c>tempo_limite_s</c> deles (padrão 120 s).</summary>
    public const int SegundosDoPadrao = 6 * 60;

    public const int SegundosPorTeste = 120;

    private const int TamanhoMaximo = 1024 * 1024;

    /// <summary>
    /// A versão traz o SDK com os testes de prontidão: contrato 1.2 (ou o 1.3, que tem as mesmas regras e mais) ou
    /// <c>testes.prontidao</c> declarado.
    /// </summary>
    public bool TemProntidao => Contrato is "1.2" or "1.3" || DeclaraProntidao;

    /// <summary>
    /// Agent 0.5.0 (<c>contracts/dados/v1</c>): as rotinas de manutenção dos dados declaradas em <c>manutencao</c>
    /// (<c>validar</c>, <c>backup</c>... → <c>modulo:funcao</c>). Só estas rodam.
    /// </summary>
    public IReadOnlyDictionary<string, string> Rotinas { get; init; } = new Dictionary<string, string>(StringComparer.Ordinal);

    /// <summary><c>persistencia.tipo</c> (<c>nenhuma</c>, <c>arquivos</c>, <c>banco_local</c>...); <c>null</c> se a versão não declara.</summary>
    public string? Persistencia { get; init; }

    /// <summary><c>persistencia.estrutura</c>: a versão da estrutura dos dados que esta versão da automação espera.</summary>
    public int? EstruturaDosDados { get; init; }

    /// <summary>O tempo que os testes podem levar, pelo que a versão declara (o tempo limite da rodada sai daqui).</summary>
    public int SegundosDosTestes => SegundosDoPadrao + TemposDosTestes.Sum();

    /// <summary>As chaves declaradas em <c>configuracao</c>.</summary>
    public IReadOnlyList<string> Chaves => Campos.Select(c => c.Chave).ToList();

    /// <summary>Os campos obrigatórios sem valor em <paramref name="valores"/> e sem padrão (o SDK cobraria na hora de rodar).</summary>
    public IReadOnlyList<CampoDaConfiguracao> Faltando(JsonObject valores)
    {
        ArgumentNullException.ThrowIfNull(valores);
        return Campos.Where(c => c.Obrigatorio && !c.TemPadrao && !TemValor(valores[c.Chave])).ToList();
    }

    /// <summary><c>null</c>: o pacote não traz a descrição. Descrição ilegível num pacote assinado: <see cref="FalhaDoPacote"/>.</summary>
    public static DescricaoDaVersao? Ler(string pastaDoPacote)
    {
        string arquivo = Path.Combine(pastaDoPacote, ".portal", "automacao.json");
        if (!File.Exists(arquivo))
        {
            return null;
        }

        JsonObject descricao;
        try
        {
            if (new FileInfo(arquivo).Length > TamanhoMaximo)
            {
                throw new FalhaDoPacote(CodigosDeErro.DescricaoInvalida, $"{Caminho} maior que {TamanhoMaximo} bytes");
            }

            descricao = JsonNode.Parse(File.ReadAllBytes(arquivo), documentOptions: new JsonDocumentOptions { MaxDepth = 64 }) as JsonObject
                ?? throw new FalhaDoPacote(CodigosDeErro.DescricaoInvalida, $"{Caminho} não é um objeto JSON");
        }
        catch (JsonException ex)
        {
            throw new FalhaDoPacote(CodigosDeErro.DescricaoInvalida, $"{Caminho} ilegível: {ex.Message}");
        }

        var campos = new List<CampoDaConfiguracao>();
        foreach (JsonObject campo in (descricao["configuracao"] as JsonArray ?? new JsonArray()).OfType<JsonObject>())
        {
            if (P.Texto(campo, "chave") is { } chave && ConfiguracoesDasAutomacoes.ChaveDeCampoValida(chave) && campos.All(c => c.Chave != chave))
            {
                campos.Add(new CampoDaConfiguracao(chave, P.Texto(campo, "rotulo") ?? chave, Verdadeiro(campo["obrigatorio"]), TemValor(campo["padrao"])));
            }
        }

        JsonArray? prontidao = descricao["testes"]?["prontidao"] as JsonArray;
        var tempos = (prontidao ?? new JsonArray()).OfType<JsonObject>()
            .Select(teste => teste["tempo_limite_s"] is JsonValue valor && valor.TryGetValue(out int segundos) && segundos > 0 ? Math.Min(segundos, 3600) : SegundosPorTeste)
            .ToList();
        var rotinas = new Dictionary<string, string>(StringComparer.Ordinal);
        foreach ((string nome, JsonNode? rotina) in descricao["manutencao"] as JsonObject ?? [])
        {
            if (rotina is JsonValue valor && valor.TryGetValue(out string? alvo) && alvo.Length is > 0 and <= 300 && nome.Length <= 40)
            {
                rotinas[nome] = alvo;
            }
        }

        JsonObject? persistencia = descricao["persistencia"] as JsonObject;
        return new DescricaoDaVersao(campos, VersaoDoContrato(descricao["schema_version"]), prontidao is not null, tempos)
        {
            Rotinas = rotinas,
            Persistencia = P.Texto(persistencia, "tipo"),
            EstruturaDosDados = persistencia?["estrutura"] is JsonValue e && e.TryGetValue(out int estrutura) && estrutura is >= 0 and <= 100_000
                ? estrutura
                : null,
        };
    }

    /// <summary>Valor de verdade: nem ausente, nem nulo, nem texto vazio (falso e zero valem).</summary>
    public static bool TemValor(JsonNode? valor) =>
        valor is not null && !(valor is JsonValue texto && texto.TryGetValue(out string? s) && s.Length == 0);

    /// <summary><c>schema_version</c> vem como texto ("1.2") ou número (1.2).</summary>
    private static string? VersaoDoContrato(JsonNode? valor)
    {
        if (valor is not JsonValue simples)
        {
            return null;
        }

        if (simples.TryGetValue(out string? texto))
        {
            return texto;
        }

        return simples.TryGetValue(out double numero) ? numero.ToString(CultureInfo.InvariantCulture) : null;
    }

    private static bool Verdadeiro(JsonNode? valor) => valor is JsonValue simples && simples.TryGetValue(out bool sim) && sim;
}
