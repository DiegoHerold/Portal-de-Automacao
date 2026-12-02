namespace Biason.Agent.Confianca;

/// <summary>O que uma chave do Key Vault pode assinar.</summary>
public enum Papel
{
    /// <summary>Versões do Agent e do ajudante.</summary>
    Agent,

    /// <summary>Automações, runtimes e navegadores.</summary>
    Conteudo,
}

public enum TipoDePublicacao
{
    Agent,
    Automacao,
    Runtime,
    Navegador,

    /// <summary>O código de uma pasta local (Fase 5c): sem pacote; os arquivos da pasta e a entrada, assinados.</summary>
    Pasta,
}

public static class TextosDoContrato
{
    public static string ParaContrato(this Papel papel) => papel switch
    {
        Papel.Agent => "agent",
        Papel.Conteudo => "conteudo",
        _ => throw new ArgumentOutOfRangeException(nameof(papel), papel, "papel desconhecido"),
    };

    public static string ParaContrato(this TipoDePublicacao tipo) => tipo switch
    {
        TipoDePublicacao.Agent => "agent",
        TipoDePublicacao.Automacao => "automacao",
        TipoDePublicacao.Runtime => "runtime",
        TipoDePublicacao.Navegador => "navegador",
        TipoDePublicacao.Pasta => "pasta",
        _ => throw new ArgumentOutOfRangeException(nameof(tipo), tipo, "tipo desconhecido"),
    };

    /// <summary>Tipo <c>agent</c> exige chave de papel <c>agent</c>; os outros, <c>conteudo</c>.</summary>
    public static Papel PapelExigido(this TipoDePublicacao tipo) =>
        tipo == TipoDePublicacao.Agent ? Papel.Agent : Papel.Conteudo;
}

/// <summary>Uma chave do Key Vault que a raiz declarou.</summary>
public sealed record ChaveDeclarada(string KeyId, Papel Papel, ChavePublicaP256 ChavePublica);

/// <summary>O arquivo que a máquina baixa: tamanho e SHA-256 conferidos antes de abrir.</summary>
public sealed record PacoteDeclarado(string Sha256, long Tamanho);

/// <summary>Um arquivo de dentro do ZIP, com o caminho como no ZIP (separado por <c>/</c>).</summary>
public sealed record ArquivoDoPacote(string Caminho, string Sha256, long Tamanho);

public sealed record Wheel(string Nome, string Sha256);

public sealed record Dependencias(string LockSha256, IReadOnlyList<Wheel> Wheels);

/// <summary>Como a automação ocupa a máquina: <c>tela</c> roda sozinha (ADR-019); as outras, ao lado de outras.</summary>
public enum ModoDaEntrada
{
    Tela,
    Navegador,
    SegundoPlano,
}

/// <summary>O que o Agent chama para rodar o pacote.</summary>
public enum TipoDaEntrada
{
    /// <summary>O script em <see cref="Entrada.Caminho"/>.</summary>
    PowershellScript,

    /// <summary>O <c>.exe</c> em <see cref="Entrada.Caminho"/>.</summary>
    Executable,

    /// <summary><c>python -m</c> <see cref="Entrada.Modulo"/>.</summary>
    PythonModule,

    /// <summary>A <see cref="Entrada.Funcao"/> de <see cref="Entrada.Modulo"/>.</summary>
    PythonFunction,
}

/// <summary>
/// Como rodar o pacote de uma automação (<c>entrada</c> do manifesto, só no tipo <c>automacao</c>). O Agent só
/// aprende a rodar a automação por aqui, assinado: o Portal nunca manda caminho nem linha de comando (regra S3).
/// <see cref="Caminho"/> (powershell-script e executable) é sempre um dos arquivos do pacote; <see cref="Modulo"/>
/// (python-module e python-function) e <see cref="Funcao"/> (python-function) só nos tipos deles.
/// <see cref="Argumentos"/> vem vazio quando o manifesto não traz.
/// </summary>
public sealed record Entrada(
    ModoDaEntrada Modo,
    TipoDaEntrada Tipo,
    string? Caminho,
    string? Modulo,
    string? Funcao,
    IReadOnlyList<string> Argumentos);

/// <summary>
/// O manifesto de uma versão (<c>manifesto.schema.json</c>). <see cref="Arquivos"/> é null quando o manifesto não
/// lista; <see cref="Entrada"/> só existe (e sempre existe) nos tipos <see cref="TipoDePublicacao.Automacao"/> e
/// <see cref="TipoDePublicacao.Pasta"/>. <see cref="Pacote"/> só é null no tipo pasta (que sempre lista os arquivos).
/// </summary>
public sealed record Manifesto(
    TipoDePublicacao Tipo,
    string Chave,
    string Versao,
    string VersaoMinima,
    DateTimeOffset PublicadoEm,
    string? Commit,
    PacoteDeclarado? Pacote,
    IReadOnlyList<ArquivoDoPacote>? Arquivos,
    Dependencias? Dependencias,
    Entrada? Entrada);

/// <summary>Declaração de chaves que passou pela raiz pinada, pela validade e pela sequência.</summary>
public sealed class DeclaracaoVerificada
{
    internal DeclaracaoVerificada(
        long sequencia,
        DateTimeOffset emitidaEm,
        DateTimeOffset validaAte,
        IReadOnlyDictionary<string, ChaveDeclarada> chaves,
        string raizKeyId)
    {
        Sequencia = sequencia;
        EmitidaEm = emitidaEm;
        ValidaAte = validaAte;
        Chaves = chaves;
        RaizKeyId = raizKeyId;
    }

    /// <summary>Quem verifica guarda a maior sequência já vista e a passa na próxima verificação.</summary>
    public long Sequencia { get; }

    public DateTimeOffset EmitidaEm { get; }

    public DateTimeOffset ValidaAte { get; }

    /// <summary>Chaves declaradas, pelo key_id.</summary>
    public IReadOnlyDictionary<string, ChaveDeclarada> Chaves { get; }

    public string RaizKeyId { get; }
}

/// <summary>Envelope que passou pela declaração: chave, papel, assinatura, versão mínima e piso.</summary>
public sealed class ManifestoVerificado
{
    internal ManifestoVerificado(Manifesto manifesto, string assinadoPor, string digestSha256Hex)
    {
        Manifesto = manifesto;
        AssinadoPor = assinadoPor;
        DigestSha256Hex = digestSha256Hex;
    }

    public Manifesto Manifesto { get; }

    /// <summary>key_id da assinatura que conferiu.</summary>
    public string AssinadoPor { get; }

    /// <summary>SHA-256 do JCS do manifesto (o que a chave assinou), em hex minúsculo.</summary>
    public string DigestSha256Hex { get; }
}
