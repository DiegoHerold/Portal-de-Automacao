using System.Drawing;
using System.Windows.Forms;
using Biason.Agent.Bandeja;

namespace Biason.Agent.Core.Tests;

/// <summary>ADR-053: a marca do Portal Biason (o "B" em blocos de agent/marca/portal-biason.svg) na bandeja e na janela.</summary>
public sealed class MarcaTests
{
    [Fact]
    public void Desenha_o_B_em_blocos_no_quadrado_da_marca()
    {
        using Bitmap marca = Visual.Marca(64);
        Assert.Equal(Color.White.ToArgb(), marca.GetPixel(20, 32).ToArgb());   // a haste
        Assert.Equal(Color.White.ToArgb(), marca.GetPixel(34, 20).ToArgb());   // a barriga de cima
        Assert.Equal(Visual.Nevoa.ToArgb(), marca.GetPixel(40, 42).ToArgb());  // a barriga de baixo
        Assert.NotEqual(Color.White.ToArgb(), marca.GetPixel(26, 20).ToArgb()); // o vão entre a haste e as barrigas
        Assert.Equal(255, marca.GetPixel(32, 4).A);                             // o fundo
        Assert.Equal(0, marca.GetPixel(0, 0).A);                                // o canto arredondado
    }

    [Fact]
    public void O_icone_leva_todos_os_tamanhos_e_a_bandeja_usa_o_pequeno_do_Windows()
    {
        using var arquivo = new MemoryStream();
        Visual.IconeDo(Sinal.Atencao).Save(arquivo);
        byte[] ico = arquivo.ToArray();
        Assert.Equal(7, BitConverter.ToUInt16(ico, 4));

        Icon bandeja = Visual.IconeDaBandeja(Sinal.Atencao);
        Assert.Equal(SystemInformation.SmallIconSize, bandeja.Size);
        using Bitmap pequena = bandeja.ToBitmap();
        Color ponto = pequena.GetPixel(pequena.Width - pequena.Width / 5, pequena.Height - pequena.Height / 5);
        Assert.Equal(Visual.Atencao.ToArgb(), ponto.ToArgb());
    }
}
