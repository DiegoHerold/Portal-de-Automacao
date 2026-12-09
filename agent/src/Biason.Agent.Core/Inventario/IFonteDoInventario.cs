namespace Biason.Agent.Core.Inventario;

/// <summary>Qual visão do registro: a do processo, a de 64 bits ou a de 32 bits (<c>WOW6432Node</c>).</summary>
public enum VistaDoRegistro
{
    Nativa,
    Bits64,
    Bits32,
}

/// <summary>Um volume fixo com letra (<c>C:</c>).</summary>
public sealed record VolumeDoDisco(string Nome, string? SistemaDeArquivos, long TotalMb, long LivreMb);

/// <summary>A conta do processo do núcleo: o SID e o nome traduzido (o coletor nunca manda nome de pessoa).</summary>
public sealed record ContaDoProcesso(string Sid, string? Nome);

/// <summary>
/// De onde o inventário lê (só leitura): o registro, sempre do <c>HKLM</c>, e as pastas e arquivos da máquina. Os
/// testes usam uma fonte falsa; a de verdade é <see cref="FonteDoWindows"/>.
/// </summary>
public interface IFonteDoInventario
{
    /// <summary>Os nomes das subchaves de <c>HKLM\<paramref name="caminho"/></c>; vazio se não existe ou não dá para ler.</summary>
    IReadOnlyList<string> Subchaves(VistaDoRegistro vista, string caminho);

    /// <summary>
    /// Os valores de <c>HKLM\<paramref name="caminho"/></c> (o padrão é <c>""</c>; texto, número ou lista de textos;
    /// nomes sem diferença de maiúsculas). <c>null</c> se a chave não existe ou não dá para ler.
    /// </summary>
    IReadOnlyDictionary<string, object>? Valores(VistaDoRegistro vista, string caminho);

    /// <summary>Windows de 64 bits: o registro tem as duas visões.</summary>
    bool SistemaDe64Bits { get; }

    /// <summary><c>x64</c>, <c>x86</c> ou <c>arm64</c> (do Windows, não do processo); <c>null</c> se outra.</summary>
    string? Arquitetura { get; }

    int ProcessadoresLogicos { get; }

    long? MemoriaTotalMb { get; }

    IReadOnlyList<VolumeDoDisco> Volumes();

    /// <summary>As pastas de programas do Windows (<c>Program Files</c> e <c>Program Files (x86)</c>).</summary>
    IReadOnlyList<string> PastasDeProgramas();

    /// <summary>Os nomes das subpastas; vazio se não existe ou não dá para ler.</summary>
    IReadOnlyList<string> Subpastas(string pasta);

    bool ArquivoExiste(string caminho);

    /// <summary>A versão do arquivo (<c>16.0.18129.20158</c>); <c>null</c> se não tem ou não dá para ler.</summary>
    string? VersaoDoArquivo(string caminho);

    /// <summary>O estado de cada serviço Win32 (<c>executando</c>, <c>parado</c>, <c>outro</c>); <c>null</c> se não dá para ler.</summary>
    IReadOnlyDictionary<string, string>? EstadosDosServicos();

    ContaDoProcesso Conta();

    bool ContaEAdministradora();

    long? LivreMb(string pasta);

    /// <summary>O núcleo consegue gravar na pasta (cria, se faltar, e apaga o arquivo de teste).</summary>
    bool Gravavel(string pasta);
}
