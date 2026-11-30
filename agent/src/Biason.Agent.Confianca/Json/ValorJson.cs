namespace Biason.Agent.Confianca.Json;

/// <summary>Um valor JSON no perfil do contrato: texto, inteiro, booleano, null, lista ou objeto (sem número com casa decimal).</summary>
public abstract record ValorJson;

public sealed record JsonNulo : ValorJson
{
    public static readonly JsonNulo Instancia = new();
}

public sealed record JsonBooleano(bool Valor) : ValorJson;

public sealed record JsonInteiro(long Valor) : ValorJson;

public sealed record JsonTexto(string Valor) : ValorJson;

public sealed record JsonLista(IReadOnlyList<ValorJson> Itens) : ValorJson;

/// <summary>Objeto JSON. As chaves são únicas: o leitor recusa chave repetida.</summary>
public sealed record JsonObjeto(IReadOnlyDictionary<string, ValorJson> Membros) : ValorJson;
