using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Contrato;

/// <summary>Uma assinatura ES256 como veio no documento (ainda não conferida).</summary>
internal sealed record AssinaturaLida(string KeyId, string Valor);

/// <summary>Declaração na forma do contrato. <see cref="Conteudo"/> é o objeto <c>declaracao</c>, que a raiz assina.</summary>
internal sealed record DeclaracaoLida(
    ValorJson Conteudo,
    DateTimeOffset EmitidaEm,
    DateTimeOffset ValidaAte,
    long Sequencia,
    IReadOnlyDictionary<string, ChaveDeclarada> Chaves,
    AssinaturaLida Assinatura);

/// <summary>
/// <c>declaracao-de-chaves.schema.json</c> e as regras que o schema não expressa: <c>valida_ate</c> depois de
/// <c>emitida_em</c> e no máximo 366 dias depois; cada key_id é o calculado da chave; chave P-256; key_id únicos.
/// </summary>
internal static class LeitorDaDeclaracao
{
    private static readonly string[] CamposDoDocumento = ["declaracao", "assinatura"];
    private static readonly string[] CamposDaDeclaracao = ["formato", "emitida_em", "valida_ate", "sequencia", "chaves"];
    private static readonly string[] CamposDaChave = ["key_id", "papel", "chave_publica"];
    private static readonly string[] CamposDaAssinatura = ["key_id", "alg", "assinatura"];

    public static DeclaracaoLida Ler(ValorJson documento)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(documento, "", CamposDoDocumento);
        ValorJson conteudo = campos["declaracao"];
        IReadOnlyDictionary<string, ValorJson> declaracao = Forma.Objeto(conteudo, "/declaracao", CamposDaDeclaracao);

        Forma.Constante(declaracao["formato"], "/declaracao/formato", Forma.FormatoDaDeclaracao);
        DateTimeOffset emitidaEm = Forma.DataHora(declaracao["emitida_em"], "/declaracao/emitida_em");
        DateTimeOffset validaAte = Forma.DataHora(declaracao["valida_ate"], "/declaracao/valida_ate");
        long sequencia = Forma.Inteiro(declaracao["sequencia"], "/declaracao/sequencia", minimo: 1);
        IReadOnlyDictionary<string, ChaveDeclarada> chaves = LerChaves(declaracao["chaves"], "/declaracao/chaves");
        AssinaturaLida assinatura = LerAssinatura(campos["assinatura"], "/assinatura");

        if (validaAte <= emitidaEm)
        {
            throw Forma.Invalido("/declaracao/valida_ate", "não é depois de emitida_em");
        }

        if (validaAte - emitidaEm > Limites.ValidadeMaximaDaDeclaracao)
        {
            throw Forma.Invalido("/declaracao/valida_ate", "validade acima de 366 dias");
        }

        return new DeclaracaoLida(conteudo, emitidaEm, validaAte, sequencia, chaves, assinatura);
    }

    /// <summary>Uma assinatura (<c>common.schema.json#/$defs/assinatura</c>); também a do envelope.</summary>
    public static AssinaturaLida LerAssinatura(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, CamposDaAssinatura);
        string keyId = Forma.KeyId(campos["key_id"], $"{onde}/key_id");
        Forma.Constante(campos["alg"], $"{onde}/alg", Forma.Algoritmo);
        string texto = Forma.Texto(campos["assinatura"], $"{onde}/assinatura");
        if (!Padroes.TextoDaAssinatura().IsMatch(texto))
        {
            throw Forma.Invalido($"{onde}/assinatura", "não é base64url sem padding (até 128 caracteres)");
        }

        return new AssinaturaLida(keyId, texto);
    }

    private static Dictionary<string, ChaveDeclarada> LerChaves(ValorJson valor, string onde)
    {
        IReadOnlyList<ValorJson> itens = Forma.Lista(valor, onde, minimo: 1, maximo: Limites.ChavesDeclaradas);
        var chaves = new Dictionary<string, ChaveDeclarada>(StringComparer.Ordinal);
        for (int i = 0; i < itens.Count; i++)
        {
            ChaveDeclarada chave = LerChave(itens[i], $"{onde}/{i}");
            if (!chaves.TryAdd(chave.KeyId, chave))
            {
                throw Forma.Invalido($"{onde}/{i}/key_id", $"key_id repetido: {chave.KeyId}");
            }
        }

        return chaves;
    }

    private static ChaveDeclarada LerChave(ValorJson valor, string onde)
    {
        IReadOnlyDictionary<string, ValorJson> campos = Forma.Objeto(valor, onde, CamposDaChave);
        string keyId = Forma.KeyId(campos["key_id"], $"{onde}/key_id");
        Papel papel = Forma.Papel(campos["papel"], $"{onde}/papel");
        string pem = Forma.ChavePublicaPem(campos["chave_publica"], $"{onde}/chave_publica");

        ChavePublicaP256 chavePublica;
        try
        {
            chavePublica = ChavePublicaP256.LerPem(pem);
        }
        catch (ChaveInvalida erro)
        {
            throw Forma.Invalido($"{onde}/chave_publica", erro.Message);
        }

        if (chavePublica.KeyId != keyId)
        {
            throw Forma.Invalido($"{onde}/key_id", $"{keyId} não é o da chave ({chavePublica.KeyId})");
        }

        return new ChaveDeclarada(keyId, papel, chavePublica);
    }
}
