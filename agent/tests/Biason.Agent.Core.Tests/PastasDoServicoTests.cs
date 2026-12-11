namespace Biason.Agent.Core.Tests;

/// <summary>
/// A pasta de topo que o serviço não pode criar (raiz do ProgramData só de leitura para ele, como no MSI 0.5.0): o núcleo
/// usa <c>estado\pastas</c>, e a escolha fica mesmo que a pasta de topo apareça depois.
/// </summary>
public sealed class PastasDoServicoTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    [Fact]
    public void Usa_a_de_topo_quando_da_para_criar()
    {
        string raiz = Path.Combine(_pasta.Caminho, "a");
        Directory.CreateDirectory(Path.Combine(raiz, "estado"));
        Assert.Equal(Path.Combine(raiz, "backups"), PastasDoServico.Pasta(raiz, "backups"));
        Assert.True(Directory.Exists(Path.Combine(raiz, "backups")));
    }

    [Fact]
    public void Sem_permissao_na_raiz_usa_estado_e_a_escolha_fica()
    {
        string raiz = Path.Combine(_pasta.Caminho, "b");
        Directory.CreateDirectory(Path.Combine(raiz, "estado"));
        string escolhida = PastasDoServico.Escolher(raiz, "dados-das-automacoes",
            _ => throw new UnauthorizedAccessException("raiz só de leitura, como no MSI 0.5.0"));
        Assert.Equal(Path.Combine(raiz, "estado", "pastas", "dados-das-automacoes"), escolhida);
        Assert.True(Directory.Exists(escolhida));
        Assert.False(Directory.Exists(Path.Combine(raiz, "dados-das-automacoes")));

        // Um MSI novo cria a de topo depois: quem já usa estado\pastas continua lá (outro processo, sem a memória).
        string outra = Path.Combine(_pasta.Caminho, "c");
        Directory.CreateDirectory(Path.Combine(outra, "estado", "pastas", "quarentena"));
        Directory.CreateDirectory(Path.Combine(outra, "quarentena"));
        Assert.Equal(Path.Combine(outra, "estado", "pastas", "quarentena"), PastasDoServico.Pasta(outra, "quarentena"));
    }

    public void Dispose() => _pasta.Dispose();
}
