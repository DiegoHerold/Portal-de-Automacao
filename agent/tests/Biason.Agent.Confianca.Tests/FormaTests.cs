using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca.Contrato;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Tests;

/// <summary>
/// A forma escrita à mão (sem validador de JSON Schema) contra os exemplos válidos e inválidos de
/// <c>contracts/examples/*/documents/</c> e as regras que o schema não expressa.
/// </summary>
public class FormaTests
{
    private static readonly string[] SchemasDaRelease = ["manifesto", "manifesto-assinado", "declaracao-de-chaves"];

    public static TheoryData<string> Exemplos => new(NomesDosExemplos());

    [Fact]
    public void Ha_exemplo_valido_e_invalido_de_cada_schema()
    {
        List<string> exemplos = NomesDosExemplos();

        foreach (string schema in SchemasDaRelease)
        {
            Assert.Contains(exemplos, exemplo => exemplo.StartsWith($"valid/{schema}", StringComparison.Ordinal));
            Assert.Contains(exemplos, exemplo => exemplo.StartsWith($"invalid/{schema}", StringComparison.Ordinal));
        }
    }

    [Theory]
    [MemberData(nameof(Exemplos))]
    public void Forma_aceita_os_validos_e_recusa_os_invalidos(string exemplo)
    {
        string[] partes = exemplo.Split('/');
        JsonElement conteudo = Vetores.LerJson("contracts", "examples", partes[0], "documents", partes[1]);
        string schema = conteudo.Texto("schema");
        byte[] documento = conteudo.GetProperty("documento").BytesDoJson();

        void Ler() => LerPelaForma(schema, documento);

        if (partes[0] == "valid")
        {
            Ler();
            return;
        }

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(Ler);
        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }

    [Fact]
    public void Recusa_caminho_repetido()
    {
        JsonObject envelope = EnvelopeValido();
        JsonArray arquivos = envelope["manifesto"]!["arquivos"]!.AsArray();
        arquivos.Add(arquivos[0]!.DeepClone());

        AssertRecusaDeForma(envelope);
    }

    [Fact]
    public void Recusa_wheel_repetida()
    {
        JsonObject envelope = EnvelopeValido();
        JsonArray wheels = envelope["manifesto"]!["dependencias"]!["wheels"]!.AsArray();
        wheels.Add(wheels[0]!.DeepClone());

        AssertRecusaDeForma(envelope);
    }

    [Fact]
    public void Recusa_key_id_de_assinatura_repetido()
    {
        JsonObject envelope = EnvelopeValido();
        JsonArray assinaturas = envelope["assinaturas"]!.AsArray();
        assinaturas.Add(assinaturas[0]!.DeepClone());

        AssertRecusaDeForma(envelope);
    }

    [Theory]
    [InlineData("C:/Windows/evil.dll")]
    [InlineData("/main.py")]
    [InlineData("automacao//main.py")]
    [InlineData("automacao/./main.py")]
    [InlineData("automacao/")]
    [InlineData("automacao\\main.py")]
    [InlineData("main.py\n")]
    public void Recusa_caminho_fora_do_contrato(string caminho)
    {
        JsonObject envelope = EnvelopeValido();
        envelope["manifesto"]!["arquivos"]![0]!["caminho"] = caminho;

        AssertRecusaDeForma(envelope);
    }

    [Fact]
    public void Le_a_entrada_da_automacao()
    {
        JsonObject envelope = EnvelopeValido();
        envelope["manifesto"]!["entrada"] = JsonNode.Parse(
            """{"modo": "tela", "tipo": "executable", "caminho": "main.py", "argumentos": ["--competencia", "2026-11", ""]}""");

        Manifesto manifesto = LeitorDoEnvelope.Ler(JsonEstrito.Ler(Encoding.UTF8.GetBytes(envelope.ToJsonString()), Limites.BytesDoEnvelope)).Manifesto;

        Entrada entrada = manifesto.Entrada!;
        Assert.Equal(
            (ModoDaEntrada.Tela, TipoDaEntrada.Executable, "main.py", (string?)null, (string?)null),
            (entrada.Modo, entrada.Tipo, entrada.Caminho, entrada.Modulo, entrada.Funcao));
        Assert.Equal(["--competencia", "2026-11", ""], entrada.Argumentos);
    }

    [Theory]
    // Automação sem entrada.
    [InlineData(null)]
    // Modo e tipo fora da lista.
    [InlineData("""{"modo": "interativo", "tipo": "python-module", "modulo": "main"}""")]
    [InlineData("""{"modo": "tela", "tipo": "browser-playwright", "modulo": "main"}""")]
    // Cada tipo só com os campos dele.
    [InlineData("""{"modo": "tela", "tipo": "executable"}""")]
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "modulo": "main"}""")]
    [InlineData("""{"modo": "tela", "tipo": "python-module", "modulo": "main", "funcao": "rodar"}""")]
    [InlineData("""{"modo": "tela", "tipo": "python-module", "modulo": "main", "caminho": "main.py"}""")]
    [InlineData("""{"modo": "tela", "tipo": "python-function", "modulo": "main"}""")]
    [InlineData("""{"modo": "tela", "tipo": "python-function", "modulo": "automacao..etapas", "funcao": "rodar"}""")]
    [InlineData("""{"modo": "tela", "tipo": "python-function", "modulo": "main", "funcao": "rodar()"}""")]
    // O caminho é um dos arquivos do pacote e segue a regra dos caminhos.
    [InlineData("""{"modo": "tela", "tipo": "powershell-script", "caminho": "rodar.ps1"}""")]
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "../main.py"}""")]
    // Argumentos: sem controles, até 32, cada um até 512.
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "argumentos": ["a\nb"]}""")]
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "argumentos": ["a\u007f"]}""")]
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "argumentos": "--competencia 2026-11"}""")]
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "argumentos": [1]}""")]
    // Campo fora do contrato (nada de linha de comando).
    [InlineData("""{"modo": "tela", "tipo": "executable", "caminho": "main.py", "comando": "cmd /c del"}""")]
    public void Recusa_entrada_fora_do_contrato(string? entrada)
    {
        JsonObject envelope = EnvelopeValido();
        JsonObject manifesto = envelope["manifesto"]!.AsObject();
        manifesto.Remove("entrada");
        if (entrada is not null)
        {
            manifesto["entrada"] = JsonNode.Parse(entrada);
        }

        AssertRecusaDeForma(envelope);
    }

    [Fact]
    public void Recusa_argumentos_demais_ou_grandes_demais()
    {
        foreach (JsonArray argumentos in new[] { new JsonArray([.. Enumerable.Range(0, 33).Select(_ => (JsonNode?)JsonValue.Create("x"))]), new JsonArray(new string('x', 513)) })
        {
            JsonObject envelope = EnvelopeValido();
            envelope["manifesto"]!["entrada"]!["argumentos"] = argumentos;

            AssertRecusaDeForma(envelope);
        }
    }

    [Fact]
    public void Recusa_entrada_em_quem_nao_e_automacao()
    {
        JsonObject envelope = EnvelopeValido();
        envelope["manifesto"]!["tipo"] = "runtime";

        AssertRecusaDeForma(envelope);
    }

    [Fact]
    public void Recusa_caminho_da_entrada_sem_lista_de_arquivos()
    {
        JsonObject envelope = EnvelopeValido();
        JsonObject manifesto = envelope["manifesto"]!.AsObject();
        manifesto.Remove("arquivos");
        manifesto["entrada"] = JsonNode.Parse("""{"modo": "tela", "tipo": "executable", "caminho": "main.py"}""");

        AssertRecusaDeForma(envelope);
    }

    [Theory]
    [InlineData("2026-02-30T12:00:00Z")]
    [InlineData("2026-11-26T15:00:00Z\n")]
    [InlineData("2026-11-26T15:00:00+00:00")]
    public void Recusa_data_fora_do_contrato(string data)
    {
        JsonObject envelope = EnvelopeValido();
        envelope["manifesto"]!["publicado_em"] = data;

        AssertRecusaDeForma(envelope);
    }

    /// <summary><c>valid/manifesto.json</c>, <c>invalid/manifesto--tipo-desconhecido.json</c>... só os dos schemas da release que o Agent lê.</summary>
    private static List<string> NomesDosExemplos()
    {
        var nomes = new List<string>();
        foreach (string situacao in new[] { "valid", "invalid" })
        {
            string pasta = Vetores.Caminho("contracts", "examples", situacao, "documents");
            foreach (string arquivo in Directory.EnumerateFiles(pasta, "*.json"))
            {
                string schema = Path.GetFileNameWithoutExtension(arquivo).Split("--")[0];
                if (SchemasDaRelease.Contains(schema))
                {
                    nomes.Add($"{situacao}/{Path.GetFileName(arquivo)}");
                }
            }
        }

        nomes.Sort(StringComparer.Ordinal);
        return nomes;
    }

    private static void LerPelaForma(string schema, byte[] documento)
    {
        ValorJson valor = JsonEstrito.Ler(documento, Limites.BytesDoEnvelope);
        switch (schema)
        {
            case "release/v1/manifesto.schema.json":
                LeitorDoManifesto.Ler(valor, "");
                break;
            case "release/v1/manifesto-assinado.schema.json":
                LeitorDoEnvelope.Ler(valor);
                break;
            case "release/v1/declaracao-de-chaves.schema.json":
                LeitorDaDeclaracao.Ler(valor);
                break;
            default:
                throw new InvalidOperationException($"schema sem leitor: {schema}");
        }
    }

    private static JsonObject EnvelopeValido()
    {
        JsonElement caso = Vetores.Item(Vetores.Release, "nome", "valido-automacao", "cadeia", "casos");
        JsonObject envelope = JsonNode.Parse(caso.GetProperty("envelope").GetRawText())!.AsObject();

        // O envelope de partida passa pela forma: o que recusar depois é pela mudança feita no teste.
        LeitorDoEnvelope.Ler(JsonEstrito.Ler(Encoding.UTF8.GetBytes(envelope.ToJsonString()), Limites.BytesDoEnvelope));
        return envelope;
    }

    private static void AssertRecusaDeForma(JsonObject envelope)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(envelope.ToJsonString());

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(
            () => LeitorDoEnvelope.Ler(JsonEstrito.Ler(bytes, Limites.BytesDoEnvelope)));

        Assert.Equal(CodigoDeRecusa.ManifestoInvalido, recusa.Codigo);
    }
}
