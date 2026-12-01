using System.Buffers.Text;
using System.Text;
using System.Text.Json;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Tests;

public class DeclaracaoTests
{
    public static TheoryData<string> Casos => Vetores.Valores(Vetores.Release, "nome", "declaracao", "casos");

    [Theory]
    [MemberData(nameof(Casos))]
    public void Declaracao_tem_o_resultado_do_vetor(string nome)
    {
        JsonElement caso = Vetores.Item(Vetores.Release, "nome", nome, "declaracao", "casos");
        var verificador = new VerificadorDePublicacao(caso.TextoOuNull("raiz"), new RelogioFixo(Vetores.Data(caso.Texto("agora"))));
        byte[] declaracao = caso.GetProperty("declaracao").BytesDoJson();
        long sequenciaVista = caso.GetProperty("sequencia_vista").GetInt64();

        if (caso.Texto("resultado") == "recusa")
        {
            PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => verificador.VerificarDeclaracao(declaracao, sequenciaVista));
            Assert.Equal(caso.Texto("codigo"), recusa.Codigo.ParaContrato());
            return;
        }

        DeclaracaoVerificada verificada = verificador.VerificarDeclaracao(declaracao, sequenciaVista);

        JsonElement conteudo = caso.GetProperty("declaracao").GetProperty("declaracao");
        Assert.Equal(conteudo.GetProperty("sequencia").GetInt64(), verificada.Sequencia);
        Assert.Equal(ChavePublicaP256.LerPem(caso.Texto("raiz")).KeyId, verificada.RaizKeyId);
        if (caso.TryGetProperty("conferencia", out JsonElement conferencia))
        {
            byte[] jcs = Jcs.Canonicalizar(conteudo.BytesDoJson());
            Assert.Equal(conferencia.Texto("declaracao_jcs"), Encoding.UTF8.GetString(jcs));
            Assert.Equal(conferencia.Texto("digest_sha256_hex"), Convert.ToHexStringLower(System.Security.Cryptography.SHA256.HashData(jcs)));
            Assert.Equal(conferencia.Texto("raiz_key_id"), verificada.RaizKeyId);
            Dictionary<string, string> papeis = conferencia.GetProperty("chaves").EnumerateObject()
                .ToDictionary(chave => chave.Name, chave => chave.Value.GetString()!);
            Assert.Equal(papeis, verificada.Chaves.ToDictionary(chave => chave.Key, chave => chave.Value.Papel.ParaContrato()));
        }
    }
}

public class CadeiaTests
{
    public static TheoryData<string> Casos => Vetores.Valores(Vetores.Release, "nome", "cadeia", "casos");

    [Theory]
    [MemberData(nameof(Casos))]
    public void Cadeia_tem_o_resultado_do_vetor(string nome)
    {
        JsonElement caso = Vetores.Item(Vetores.Release, "nome", nome, "cadeia", "casos");
        var verificador = new VerificadorDePublicacao(caso.TextoOuNull("raiz"), new RelogioFixo(Vetores.Data(caso.Texto("agora"))));
        byte[] envelope = Envelope(caso);
        byte[] declaracao = caso.GetProperty("declaracao").BytesDoJson();
        long sequenciaVista = caso.GetProperty("sequencia_vista").GetInt64();
        string? piso = caso.TextoOuNull("piso");
        using var pacote = new MemoryStream(Convert.FromBase64String(caso.Texto("pacote_base64")));

        if (caso.Texto("resultado") == "recusa")
        {
            PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(
                () => verificador.VerificarPublicacao(envelope, pacote, declaracao, sequenciaVista, piso));
            Assert.Equal(caso.Texto("codigo"), recusa.Codigo.ParaContrato());
            return;
        }

        ManifestoVerificado verificado = verificador.VerificarPublicacao(envelope, pacote, declaracao, sequenciaVista, piso);

        JsonElement manifesto = caso.GetProperty("envelope").GetProperty("manifesto");
        Assert.Equal(manifesto.Texto("versao"), verificado.Manifesto.Versao);
        if (!caso.TryGetProperty("conferencia", out JsonElement conferencia))
        {
            return;
        }

        // Cada caso traz só parte dos valores intermediários: confere os que vierem.
        if (conferencia.TryGetProperty("assinado_por", out JsonElement assinadoPor))
        {
            Assert.Equal(assinadoPor.GetString(), verificado.AssinadoPor);
        }

        if (conferencia.TryGetProperty("manifesto_jcs", out JsonElement manifestoJcs))
        {
            byte[] jcs = Jcs.Canonicalizar(manifesto.BytesDoJson());
            Assert.Equal(manifestoJcs.GetString(), Encoding.UTF8.GetString(jcs));
            Assert.Equal(conferencia.Texto("digest_sha256_hex"), verificado.DigestSha256Hex);
            Assert.Equal(conferencia.Texto("digest_base64url"), Base64Url.EncodeToString(Convert.FromHexString(verificado.DigestSha256Hex)));
        }
    }

    [Fact]
    public void A_entrada_assinada_vem_no_manifesto_verificado()
    {
        JsonElement caso = Vetores.Item(Vetores.Release, "nome", "valido-powershell", "cadeia", "casos");
        var verificador = new VerificadorDePublicacao(caso.TextoOuNull("raiz"), new RelogioFixo(Vetores.Data(caso.Texto("agora"))));
        using var pacote = new MemoryStream(Convert.FromBase64String(caso.Texto("pacote_base64")));

        ManifestoVerificado verificado = verificador.VerificarPublicacao(
            Envelope(caso), pacote, caso.GetProperty("declaracao").BytesDoJson(), caso.GetProperty("sequencia_vista").GetInt64(), piso: null);

        Entrada entrada = verificado.Manifesto.Entrada!;
        Assert.Equal(ModoDaEntrada.Tela, entrada.Modo);
        Assert.Equal(TipoDaEntrada.PowershellScript, entrada.Tipo);
        Assert.Equal("rodar.ps1", entrada.Caminho);
        Assert.Null(entrada.Modulo);
        Assert.Null(entrada.Funcao);
        Assert.Equal(["-Competencia", "2026-11"], entrada.Argumentos);
        Assert.Contains(verificado.Manifesto.Arquivos!, arquivo => arquivo.Caminho == entrada.Caminho);

        JsonElement automacao = Vetores.Item(Vetores.Release, "nome", "valido-automacao", "cadeia", "casos");
        var outro = new VerificadorDePublicacao(automacao.TextoOuNull("raiz"), new RelogioFixo(Vetores.Data(automacao.Texto("agora"))));
        using var pacoteDaAutomacao = new MemoryStream(Convert.FromBase64String(automacao.Texto("pacote_base64")));
        Entrada python = outro.VerificarPublicacao(
            Envelope(automacao), pacoteDaAutomacao, automacao.GetProperty("declaracao").BytesDoJson(), 0, piso: null).Manifesto.Entrada!;
        Assert.Equal((TipoDaEntrada.PythonFunction, "automacao.etapas", "rodar", (string?)null), (python.Tipo, python.Modulo, python.Funcao, python.Caminho));
        Assert.Empty(python.Argumentos);
    }

    /// <summary>O envelope como objeto JSON ou, nos casos que só existem no texto (N.0, chave repetida), o texto.</summary>
    private static byte[] Envelope(JsonElement caso)
    {
        if (caso.TryGetProperty("envelope", out JsonElement envelope))
        {
            return envelope.BytesDoJson();
        }

        return Encoding.UTF8.GetBytes(caso.Texto("envelope_texto"));
    }
}

public class CodigosDeRecusaTests
{
    [Fact]
    public void Codigos_sao_os_do_contrato_na_mesma_ordem()
    {
        JsonElement codigos = Vetores.LerJson("contracts", "release", "v1", "codigos-de-recusa.json");
        List<string> doContrato = codigos.GetProperty("enum").EnumerateArray().Select(codigo => codigo.GetString()!).ToList();
        List<string> descritos = codigos.GetProperty("x-descricao").EnumerateObject().Select(codigo => codigo.Name).ToList();

        List<string> daBiblioteca = Enum.GetValues<CodigoDeRecusa>().Select(codigo => codigo.ParaContrato()).ToList();

        Assert.Equal(doContrato, daBiblioteca);
        Assert.Equal(doContrato.Order(), descritos.Order());
    }
}
