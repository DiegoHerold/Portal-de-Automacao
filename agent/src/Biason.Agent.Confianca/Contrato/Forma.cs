using System.Globalization;
using System.Text.RegularExpressions;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca.Contrato;

/// <summary>
/// Peças da conferência de forma dos documentos de <c>contracts/release/v1</c>, escritas à mão a partir dos
/// schemas (a biblioteca não usa validador de JSON Schema). Qualquer desvio é
/// <see cref="CodigoDeRecusa.ManifestoInvalido"/>; <c>onde</c> é o JSON Pointer, para o detalhe.
/// </summary>
internal static class Forma
{
    public const string FormatoDoManifesto = "biason-release/1";
    public const string FormatoDaDeclaracao = "biason-chaves/1";
    public const string Algoritmo = "ES256";

    private const string FormatoDaData = "yyyy-MM-dd'T'HH:mm:ss'Z'";

    public static PublicacaoRecusada Invalido(string onde, string motivo) =>
        new(CodigoDeRecusa.ManifestoInvalido, $"{(onde.Length == 0 ? "(raiz)" : onde)}: {motivo}");

    /// <summary>Objeto com todos os <paramref name="obrigatorios"/>, e nada além deles e dos <paramref name="opcionais"/>.</summary>
    public static IReadOnlyDictionary<string, ValorJson> Objeto(ValorJson valor, string onde, string[] obrigatorios, string[]? opcionais = null)
    {
        if (valor is not JsonObjeto objeto)
        {
            throw Invalido(onde, "não é objeto");
        }

        foreach (string campo in obrigatorios)
        {
            if (!objeto.Membros.ContainsKey(campo))
            {
                throw Invalido(onde, $"falta {campo}");
            }
        }

        foreach (string campo in objeto.Membros.Keys)
        {
            bool previsto = obrigatorios.Contains(campo) || (opcionais?.Contains(campo) ?? false);
            if (!previsto)
            {
                throw Invalido(onde, $"campo fora do contrato: {campo}");
            }
        }

        return objeto.Membros;
    }

    public static IReadOnlyList<ValorJson> Lista(ValorJson valor, string onde, int minimo, int maximo)
    {
        if (valor is not JsonLista lista)
        {
            throw Invalido(onde, "não é lista");
        }

        if (lista.Itens.Count < minimo || lista.Itens.Count > maximo)
        {
            throw Invalido(onde, $"precisa ter de {minimo} a {maximo} itens");
        }

        return lista.Itens;
    }

    public static string Texto(ValorJson valor, string onde)
    {
        if (valor is not JsonTexto texto)
        {
            throw Invalido(onde, "não é texto");
        }

        return texto.Valor;
    }

    /// <summary>Inteiro de <paramref name="minimo"/> até 2^53-1 (booleano não é inteiro).</summary>
    public static long Inteiro(ValorJson valor, string onde, long minimo)
    {
        if (valor is not JsonInteiro inteiro)
        {
            throw Invalido(onde, "não é inteiro");
        }

        if (inteiro.Valor < minimo || inteiro.Valor > Limites.MaiorInteiro)
        {
            throw Invalido(onde, $"fora de {minimo} a 2^53-1");
        }

        return inteiro.Valor;
    }

    public static void Constante(ValorJson valor, string onde, string esperado)
    {
        if (valor is not JsonTexto texto || texto.Valor != esperado)
        {
            throw Invalido(onde, $"precisa ser {esperado}");
        }
    }

    public static string Sha256(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.Sha256(), maximoDeCaracteres: 64, "SHA-256 em hex minúsculo");

    public static string KeyId(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.KeyId(), maximoDeCaracteres: 16, "key_id (16 hex minúsculos)");

    public static string Commit(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.Commit(), maximoDeCaracteres: 64, "commit do Git em hex minúsculo");

    public static string ChaveDoManifesto(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.ChaveDoManifesto(), maximoDeCaracteres: 120, "chave fora do formato");

    public static string NomeDaWheel(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.NomeDaWheel(), maximoDeCaracteres: 255, "nome de wheel fora do formato");

    public static string ModuloPython(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.ModuloPython(), maximoDeCaracteres: 200, "módulo Python fora do formato");

    public static string FuncaoPython(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.FuncaoPython(), maximoDeCaracteres: 100, "função Python fora do formato");

    /// <summary>Um argumento da entrada: até 512 caracteres (code points) e sem controles (U+0000 a U+001F e DEL).</summary>
    public static string Argumento(ValorJson valor, string onde)
    {
        string argumento = Texto(valor, onde);
        if (argumento.EnumerateRunes().Count() > 512)
        {
            throw Invalido(onde, "argumento acima de 512 caracteres");
        }

        if (argumento.Any(caractere => caractere < ' ' || caractere == '\u007f'))
        {
            throw Invalido(onde, "argumento com caractere de controle");
        }

        return argumento;
    }

    public static ModoDaEntrada ModoDaEntrada(ValorJson valor, string onde) => Texto(valor, onde) switch
    {
        "tela" => Confianca.ModoDaEntrada.Tela,
        "navegador" => Confianca.ModoDaEntrada.Navegador,
        "segundo_plano" => Confianca.ModoDaEntrada.SegundoPlano,
        _ => throw Invalido(onde, "modo fora de tela, navegador e segundo_plano"),
    };

    public static TipoDaEntrada TipoDaEntrada(ValorJson valor, string onde) => Texto(valor, onde) switch
    {
        "powershell-script" => Confianca.TipoDaEntrada.PowershellScript,
        "executable" => Confianca.TipoDaEntrada.Executable,
        "python-module" => Confianca.TipoDaEntrada.PythonModule,
        "python-function" => Confianca.TipoDaEntrada.PythonFunction,
        _ => throw Invalido(onde, "tipo fora de powershell-script, executable, python-module e python-function"),
    };

    public static string ChavePublicaPem(ValorJson valor, string onde) =>
        ComPadrao(valor, onde, Padroes.ChavePublicaPem(), maximoDeCaracteres: 400, "chave pública fora do PEM do contrato (LF)");

    public static string Versao(ValorJson valor, string onde)
    {
        string versao = Texto(valor, onde);
        if (versao.Length > 64 || !VersaoSemVer.EhValida(versao))
        {
            throw Invalido(onde, "versão fora do SemVer");
        }

        return versao;
    }

    /// <summary>UTC até o segundo, com Z, e uma data que existe (o <c>format: date-time</c> do schema).</summary>
    public static DateTimeOffset DataHora(ValorJson valor, string onde)
    {
        string texto = ComPadrao(valor, onde, Padroes.DataHora(), maximoDeCaracteres: 20, "data fora de AAAA-MM-DDTHH:MM:SSZ");
        bool existe = DateTimeOffset.TryParseExact(texto, FormatoDaData, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out DateTimeOffset data);
        if (!existe)
        {
            throw Invalido(onde, "data que não existe");
        }

        return data;
    }

    public static TipoDePublicacao Tipo(ValorJson valor, string onde) => Texto(valor, onde) switch
    {
        "agent" => TipoDePublicacao.Agent,
        "automacao" => TipoDePublicacao.Automacao,
        "runtime" => TipoDePublicacao.Runtime,
        "navegador" => TipoDePublicacao.Navegador,
        "pasta" => TipoDePublicacao.Pasta,
        _ => throw Invalido(onde, "tipo fora de agent, automacao, pasta, runtime e navegador"),
    };

    public static Papel Papel(ValorJson valor, string onde) => Texto(valor, onde) switch
    {
        "agent" => Confianca.Papel.Agent,
        "conteudo" => Confianca.Papel.Conteudo,
        _ => throw Invalido(onde, "papel fora de agent e conteudo"),
    };

    /// <summary>
    /// O caminho de um arquivo do ZIP, pela regra do <c>pattern</c> de <c>manifesto.schema.json</c>: relativo,
    /// com <c>/</c>, sem segmento vazio, <c>.</c> ou <c>..</c>, sem <c>\ : * ? " &lt; &gt; |</c> e sem controles;
    /// até 512 caracteres (code points, como o <c>maxLength</c> do JSON Schema conta).
    /// </summary>
    public static string Caminho(ValorJson valor, string onde)
    {
        string caminho = Texto(valor, onde);
        if (caminho.EnumerateRunes().Count() > 512)
        {
            throw Invalido(onde, "caminho acima de 512 caracteres");
        }

        if (caminho.Any(ProibidoNoCaminho))
        {
            throw Invalido(onde, "caminho com caractere proibido");
        }

        string[] segmentos = caminho.Split('/');
        if (segmentos.Any(segmento => segmento is "" or "." or ".."))
        {
            throw Invalido(onde, "caminho com segmento vazio, '.' ou '..'");
        }

        return caminho;
    }

    /// <summary>Conjuntos com itens únicos (o que o schema não expressa).</summary>
    public static void Unicos(IEnumerable<string> valores, string onde, string oQue)
    {
        var vistos = new HashSet<string>(StringComparer.Ordinal);
        foreach (string valor in valores)
        {
            if (!vistos.Add(valor))
            {
                throw Invalido(onde, $"{oQue} repetido: {valor}");
            }
        }
    }

    private static bool ProibidoNoCaminho(char caractere) =>
        caractere < ' ' || caractere == '\u007f' || "\\:*?\"<>|".Contains(caractere);

    private static string ComPadrao(ValorJson valor, string onde, Regex padrao, int maximoDeCaracteres, string motivo)
    {
        string texto = Texto(valor, onde);
        if (texto.Length > maximoDeCaracteres || !padrao.IsMatch(texto))
        {
            throw Invalido(onde, motivo);
        }

        return texto;
    }
}
