using Biason.Agent.Bandeja;

namespace Biason.Agent.Core.Tests;

/// <summary>ADR-044: o lembrete da janela fica cifrado pela conta do Windows, um por máquina, e "Sair" apaga.</summary>
public sealed class SessaoLembradaTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();
    private readonly string _antes = SessaoLembrada.Pasta;

    public SessaoLembradaTests() => SessaoLembrada.Pasta = Path.Combine(_pasta.Caminho, "sessoes");

    public void Dispose()
    {
        SessaoLembrada.Pasta = _antes;
        _pasta.Dispose();
    }

    [Fact]
    public void Guarda_cifrado_le_de_volta_e_esquece()
    {
        Assert.Null(SessaoLembrada.Ler("agt_maq65"));
        SessaoLembrada.Guardar("agt_maq65", "lembrete-secreto-123");
        string bruto = File.ReadAllText(Path.Combine(SessaoLembrada.Pasta, "agt_maq65.bin"));
        Assert.DoesNotContain("lembrete-secreto", bruto);
        Assert.Equal("lembrete-secreto-123", SessaoLembrada.Ler("agt_maq65"));
        Assert.Null(SessaoLembrada.Ler("agt_outra"));

        SessaoLembrada.Guardar("agt_maq65", "outro-lembrete");
        Assert.Equal("outro-lembrete", SessaoLembrada.Ler("agt_maq65"));
        SessaoLembrada.Esquecer("agt_maq65");
        Assert.Null(SessaoLembrada.Ler("agt_maq65"));
    }

    [Fact]
    public void Arquivo_de_outra_maquina_nao_abre_e_nome_estranho_e_recusado()
    {
        SessaoLembrada.Guardar("agt_a", "da-a");
        File.Copy(Path.Combine(SessaoLembrada.Pasta, "agt_a.bin"), Path.Combine(SessaoLembrada.Pasta, "agt_b.bin"));
        Assert.Null(SessaoLembrada.Ler("agt_b")); // a entropia é da máquina: copiado, não abre
        Assert.Throws<ArgumentException>(() => SessaoLembrada.Guardar("..\\fora", "x"));
    }
}
