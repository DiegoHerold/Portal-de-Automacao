using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Requisitos;

/// <summary>Uma regra do catálogo de componentes do Portal (<c>regra_de_deteccao</c> do estado desejado).</summary>
public sealed record RegraDeDeteccao(string Tipo, string Padrao);

/// <summary>Um programa pedido pela versão (<c>requisitos.programas[]</c> do estado desejado).</summary>
/// <param name="Versao">A faixa, como no pip (<c>&gt;=16</c>); <c>null</c>: qualquer versão.</param>
/// <param name="Regras">Vazio: o componente não está no catálogo do Portal (não conferido).</param>
public sealed record ProgramaPedido(string Chave, string? Nome, string? Versao, bool Obrigatorio, IReadOnlyList<RegraDeDeteccao> Regras)
{
    /// <summary>Lê um item de <c>requisitos.programas</c>; <c>null</c> se não tem a chave.</summary>
    public static ProgramaPedido? De(JsonNode? no)
    {
        if (no is not JsonObject objeto || P.Texto(objeto, "chave") is not { Length: > 0 } chave)
        {
            return null;
        }

        var regras = new List<RegraDeDeteccao>();
        foreach (JsonNode? regra in objeto["regras"] as JsonArray ?? [])
        {
            if (P.Texto(regra, "tipo") is { } tipo && P.Texto(regra, "padrao") is { Length: > 0 } padrao)
            {
                regras.Add(new RegraDeDeteccao(tipo, padrao));
            }
        }

        bool obrigatorio = objeto["obrigatorio"] is not JsonValue valor || !valor.TryGetValue(out bool lido) || lido;
        string? faixa = P.Texto(objeto, "versao");
        return new ProgramaPedido(chave, P.Texto(objeto, "nome"), string.IsNullOrWhiteSpace(faixa) ? null : faixa, obrigatorio, regras);
    }
}

/// <summary>O que as regras acharam no inventário.</summary>
/// <param name="Versao">A maior versão achada (com faixa, a maior que cabe nela); <c>null</c> se nenhuma conhecida.</param>
/// <param name="Atende"><c>null</c>: não conferido (componente sem regras).</param>
/// <param name="Achado">O nome do que foi achado (o da versão que aparece), para o motivo.</param>
public sealed record ResultadoDaDeteccao(bool Encontrado, string? Versao, bool? Atende, string? Achado);

/// <summary>
/// As regras de detecção de <c>contracts/desired-state/v1/README.md</c> sobre o inventário da máquina
/// (<c>agent.profile.updated.inventario</c>), iguais às do Portal e conferidas pelos mesmos casos
/// (<c>deteccao-casos.json</c>). Declarativas: nada roda na máquina. Um componente é achado se qualquer regra acha
/// alguma coisa; as expressões regulares rodam sem diferença de maiúsculas e com limite de 100 ms (passou: não achou).
/// </summary>
public static class Deteccao
{
    public static readonly TimeSpan LimiteDaExpressao = TimeSpan.FromMilliseconds(100);

    public static ResultadoDaDeteccao Avaliar(ProgramaPedido pedido, JsonObject? inventario)
    {
        ArgumentNullException.ThrowIfNull(pedido);
        if (pedido.Regras.Count == 0)
        {
            return new ResultadoDaDeteccao(false, null, null, null);
        }

        var achados = new List<(string Nome, string? Versao)>();
        foreach (RegraDeDeteccao regra in pedido.Regras)
        {
            achados.AddRange(Achar(regra, inventario));
        }

        if (achados.Count == 0)
        {
            return new ResultadoDaDeteccao(false, null, false, null);
        }

        var conhecidos = achados.Where(a => FaixaDeVersao.Numeros(a.Versao) is not null).ToList();
        if (pedido.Versao is not { } faixa)
        {
            (string Nome, string? Versao)? maior = Maior(conhecidos);
            return new ResultadoDaDeteccao(true, maior?.Versao, true, (maior ?? achados[0]).Nome);
        }

        (string Nome, string? Versao)? queCabe = Maior(conhecidos.Where(a => FaixaDeVersao.Cabe(a.Versao, faixa)).ToList());
        if (queCabe is { } cabe)
        {
            return new ResultadoDaDeteccao(true, cabe.Versao, true, cabe.Nome);
        }

        (string Nome, string? Versao)? maiorConhecido = Maior(conhecidos);
        return new ResultadoDaDeteccao(true, maiorConhecido?.Versao, false, (maiorConhecido ?? achados[0]).Nome);
    }

    /// <summary>A expressão casa em qualquer parte do texto. Expressão inválida ou mais de 100 ms: não casa.</summary>
    public static bool Casa(string padrao, string texto)
    {
        try
        {
            return Regex.IsMatch(texto, padrao, RegexOptions.IgnoreCase | RegexOptions.CultureInvariant, LimiteDaExpressao);
        }
        catch (RegexMatchTimeoutException)
        {
            return false;
        }
        catch (ArgumentException)
        {
            return false;
        }
    }

    private static IEnumerable<(string Nome, string? Versao)> Achar(RegraDeDeteccao regra, JsonObject? inventario)
    {
        switch (regra.Tipo)
        {
            case "programa":
                foreach (JsonNode? programa in Lista(inventario, "programas"))
                {
                    if (P.Texto(programa, "nome") is { } nome && Casa(regra.Padrao, nome))
                    {
                        yield return (nome, P.Texto(programa, "versao"));
                    }
                }

                break;
            case "executavel":
                foreach (JsonNode? executavel in Lista(inventario, "executaveis"))
                {
                    if (P.Texto(executavel, "nome") is { } nome && string.Equals(nome, regra.Padrao, StringComparison.OrdinalIgnoreCase))
                    {
                        yield return (nome, P.Texto(executavel, "versao"));
                    }
                }

                break;
            case "servico":
                foreach (JsonNode? servico in Lista(inventario, "servicos"))
                {
                    if (P.Texto(servico, "nome") is { } nome && string.Equals(nome, regra.Padrao, StringComparison.OrdinalIgnoreCase))
                    {
                        yield return (nome, null);
                    }
                }

                break;
            case "odbc":
                foreach (JsonNode? driver in Lista(inventario, "drivers_odbc"))
                {
                    if (driver is JsonValue valor && valor.TryGetValue(out string? nome) && Casa(regra.Padrao, nome))
                    {
                        yield return (nome, null);
                    }
                }

                break;
            case "runtime":
                foreach (JsonNode? runtime in Lista(inventario, "runtimes"))
                {
                    if (P.Texto(runtime, "chave") is { } chave && string.Equals(chave, regra.Padrao, StringComparison.Ordinal))
                    {
                        yield return (chave, P.Texto(runtime, "versao"));
                    }
                }

                break;
        }
    }

    private static JsonArray Lista(JsonObject? inventario, string nome) => inventario?[nome] as JsonArray ?? [];

    /// <summary>A maior versão (empate: a primeira achada).</summary>
    private static (string Nome, string? Versao)? Maior(IReadOnlyList<(string Nome, string? Versao)> conhecidos)
    {
        (string Nome, string? Versao)? maior = null;
        IReadOnlyList<string>? numerosDoMaior = null;
        foreach ((string Nome, string? Versao) achado in conhecidos)
        {
            IReadOnlyList<string> numeros = FaixaDeVersao.Numeros(achado.Versao)!;
            if (numerosDoMaior is null || FaixaDeVersao.Comparar(numeros, numerosDoMaior) > 0)
            {
                maior = achado;
                numerosDoMaior = numeros;
            }
        }

        return maior;
    }
}
