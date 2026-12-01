using System.Security.Principal;
using Biason.Agent.Service;

namespace Biason.Agent.Core.Tests;

/// <summary>ADR-037: as automações rodam na conta de quem instalou; o vigia passa o SID dela ao núcleo.</summary>
public sealed class ContaQueExecutaTests : IDisposable
{
    private readonly PastaTemporaria _pasta = new();

    public void Dispose() => _pasta.Dispose();

    private string Guardado => Path.Combine(_pasta.Caminho, "estado", "conta-que-executa.sid");

    [Fact]
    public void A_conta_de_quem_instalou_vira_o_sid_dela()
    {
        using WindowsIdentity eu = WindowsIdentity.GetCurrent();
        Assert.Equal(eu.User!.Value, ConfiguracaoDoVigia.SidDaContaQueExecuta(eu.Name, Guardado));
        Assert.Equal(eu.User!.Value, ConfiguracaoDoVigia.SidDaContaQueExecuta(eu.User!.Value, Guardado));
        Assert.Null(ConfiguracaoDoVigia.SidDaContaQueExecuta(null, Guardado));
        Assert.Null(ConfiguracaoDoVigia.SidDaContaQueExecuta("  ", Guardado));
        Assert.Null(ConfiguracaoDoVigia.SidDaContaQueExecuta($"conta-que-nao-existe-{Guid.NewGuid():N}"[..20], Path.Combine(_pasta.Caminho, "outro.sid")));
    }

    [Fact]
    public void Sem_alcance_do_dominio_vale_o_sid_da_ultima_vez_so_para_a_mesma_conta()
    {
        Assert.Equal("S-1-5-21-1-2-3-1001", ConfiguracaoDoVigia.SidDaContaQueExecuta(@"EMPRESA\diego", Guardado, _ => "S-1-5-21-1-2-3-1001"));
        Assert.Equal("S-1-5-21-1-2-3-1001", ConfiguracaoDoVigia.SidDaContaQueExecuta(@"EMPRESA\diego", Guardado, _ => null));
        Assert.Null(ConfiguracaoDoVigia.SidDaContaQueExecuta(@"EMPRESA\outra", Guardado, _ => null));
    }
}
