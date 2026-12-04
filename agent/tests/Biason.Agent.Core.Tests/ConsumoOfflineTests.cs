using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Tests;

public sealed class ConsumoOfflineTests
{
    [Fact]
    public async Task Dois_consumos_concorrentes_so_admitem_uma_vez()
    {
        using var pasta = new PastaTemporaria();
        using var primeiro = new ConsumoOffline(pasta.Caminho);
        using var segundo = new ConsumoOffline(pasta.Caminho);
        Guid autorizacao = Guid.NewGuid();
        string tentativa = "att_primeira";
        var resultados = await Task.WhenAll(
            Task.Run(() => primeiro.Consumir(autorizacao, tentativa)),
            Task.Run(() => segundo.Consumir(autorizacao, tentativa)));
        Assert.Single(resultados, resultado => resultado == ResultadoDoConsumoOffline.Consumida);
        Assert.Single(resultados, resultado => resultado == ResultadoDoConsumoOffline.JaConsumida);
    }

    [Fact]
    public void Reinicio_preserva_consumo_revogacao_e_unicidade_da_tentativa()
    {
        using var pasta = new PastaTemporaria();
        Guid usada = Guid.NewGuid(), revogada = Guid.NewGuid();
        string tentativa = "att_primeira";
        using (var antes = new ConsumoOffline(pasta.Caminho))
        {
            Assert.Equal(ResultadoDoConsumoOffline.Consumida, antes.Consumir(usada, tentativa));
            Assert.False(antes.Revogar(revogada));
        }
        using var depois = new ConsumoOffline(pasta.Caminho);
        Assert.Equal(ResultadoDoConsumoOffline.JaConsumida, depois.Consumir(usada, tentativa));
        Assert.Equal(ResultadoDoConsumoOffline.Conflito, depois.Consumir(usada, "att_segunda"));
        Assert.Equal(ResultadoDoConsumoOffline.Conflito, depois.Consumir(Guid.NewGuid(), tentativa));
        Assert.Equal(ResultadoDoConsumoOffline.Revogada, depois.Consumir(revogada, "att_terceira"));
        Assert.True(depois.Revogar(usada));
        Assert.Equal(ResultadoDoConsumoOffline.JaConsumida, depois.Consumir(usada, tentativa));
    }
}
