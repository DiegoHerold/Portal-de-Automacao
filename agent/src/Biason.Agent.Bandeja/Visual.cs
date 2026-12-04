using System.Drawing.Drawing2D;
using System.Drawing.Imaging;

namespace Biason.Agent.Bandeja;

/// <summary>Cores e ícones da identidade Biason (<c>docs/design-system.md</c>).</summary>
internal static class Visual
{
    public static readonly Color Noite = ColorTranslator.FromHtml("#141e37");
    public static readonly Color Marinho = ColorTranslator.FromHtml("#1b3a63");
    public static readonly Color Fundo = ColorTranslator.FromHtml("#eef2f6");
    public static readonly Color Texto = ColorTranslator.FromHtml("#2e3a52");
    public static readonly Color Apoio = ColorTranslator.FromHtml("#5e6b84");
    public static readonly Color Linha = ColorTranslator.FromHtml("#dbe3ec");
    public static readonly Color Nevoa = ColorTranslator.FromHtml("#b5ccde");
    public static readonly Color Ok = ColorTranslator.FromHtml("#1d7a4c");
    public static readonly Color Atencao = ColorTranslator.FromHtml("#a56609");
    public static readonly Color Problema = ColorTranslator.FromHtml("#b42318");
    public static readonly Color Parado = ColorTranslator.FromHtml("#5e6b84");

    /// <summary>Os tamanhos desenhados de cada ícone: o Windows escolhe o da bandeja, da barra de título e da tarefa.</summary>
    private static readonly int[] Tamanhos = [16, 20, 24, 32, 40, 48, 64];
    private static readonly Dictionary<Sinal, Icon> Icones = [];
    private static readonly Dictionary<Sinal, Icon> DaBandeja = [];

    public static Color CorDo(Sinal sinal) => sinal switch
    {
        Sinal.Ok => Ok,
        Sinal.Atencao => Atencao,
        Sinal.Problema => Problema,
        _ => Parado,
    };

    /// <summary>A marca com um ponto da cor da situação no canto, em vários tamanhos (janela e barra de tarefas).</summary>
    public static Icon IconeDo(Sinal sinal)
    {
        if (Icones.TryGetValue(sinal, out Icon? pronto))
        {
            return pronto;
        }

        using var arquivo = new MemoryStream();
        GravarIco(arquivo, Tamanhos, lado => ComPonto(lado, CorDo(sinal)));
        arquivo.Position = 0;
        var icone = new Icon(arquivo);
        Icones[sinal] = icone;
        return icone;
    }

    /// <summary>O ícone da bandeja já no tamanho pequeno do Windows (16 px a 100%, 24 px a 150%), sem reduzir um grande.</summary>
    public static Icon IconeDaBandeja(Sinal sinal)
    {
        if (!DaBandeja.TryGetValue(sinal, out Icon? pronto))
        {
            pronto = new Icon(IconeDo(sinal), SystemInformation.SmallIconSize);
            DaBandeja[sinal] = pronto;
        }
        return pronto;
    }

    /// <summary>Só a marca, sem o ponto da situação (a faixa da janela mostra a situação ao lado).</summary>
    public static Bitmap Marca(int lado = 64)
    {
        var imagem = new Bitmap(lado, lado, PixelFormat.Format32bppArgb);
        using Graphics g = Graphics.FromImage(imagem);
        g.Clear(Color.Transparent);
        DesenharMarca(g, lado);
        return imagem;
    }

    /// <summary>
    /// A marca do Portal Biason (<c>agent/marca/portal-biason.svg</c>, grade de 64): o "B" em blocos — a haste e a
    /// barriga de cima em branco, a de baixo em névoa — num quadrado marinho→noite de cantos arredondados.
    /// </summary>
    public static void DesenharMarca(Graphics g, float lado)
    {
        float u = lado / 64F;
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.PixelOffsetMode = PixelOffsetMode.HighQuality;
        using (GraphicsPath quadrado = Arredondado(new RectangleF(0, 0, lado, lado), 14 * u))
        using (var fundo = new LinearGradientBrush(new PointF(0, 0), new PointF(lado, lado), Marinho, Noite))
        {
            g.FillPath(fundo, quadrado);
        }

        using var branco = new SolidBrush(Color.White);
        using (GraphicsPath haste = Arredondado(new RectangleF(16 * u, 12 * u, 8 * u, 40 * u), 2 * u))
        {
            g.FillPath(branco, haste);
        }

        using (GraphicsPath cima = Barriga(28 * u, 12 * u, 8 * u, 8 * u))
        {
            g.FillPath(branco, cima);
        }

        using var nevoa = new SolidBrush(Nevoa);
        using GraphicsPath baixo = Barriga(28 * u, 32 * u, 10 * u, 10 * u);
        g.FillPath(nevoa, baixo);
    }

    public static GraphicsPath Arredondado(Rectangle area, int raio) => Arredondado((RectangleF)area, raio);

    public static GraphicsPath Arredondado(RectangleF area, float raio)
    {
        var caminho = new GraphicsPath();
        float d = raio * 2;
        caminho.AddArc(area.X, area.Y, d, d, 180, 90);
        caminho.AddArc(area.Right - d, area.Y, d, d, 270, 90);
        caminho.AddArc(area.Right - d, area.Bottom - d, d, d, 0, 90);
        caminho.AddArc(area.X, area.Bottom - d, d, d, 90, 90);
        caminho.CloseFigure();
        return caminho;
    }

    /// <summary>Uma barriga do "B": reta até <paramref name="x"/>+<paramref name="reta"/> e meia-volta de <paramref name="raio"/>.</summary>
    private static GraphicsPath Barriga(float x, float y, float reta, float raio)
    {
        var caminho = new GraphicsPath();
        caminho.AddLine(x, y, x + reta, y);
        caminho.AddArc(x + reta - raio, y, 2 * raio, 2 * raio, 270, 180);
        caminho.AddLine(x + reta, y + 2 * raio, x, y + 2 * raio);
        caminho.CloseFigure();
        return caminho;
    }

    private static Bitmap ComPonto(int lado, Color cor)
    {
        Bitmap imagem = Marca(lado);
        using Graphics g = Graphics.FromImage(imagem);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        // Nos tamanhos pequenos o ponto cresce em proporção, para a cor continuar visível na bandeja.
        float diametro = Math.Max(7F, lado * 0.42F);
        float borda = Math.Max(1.25F, lado / 16F);
        var ponto = new RectangleF(lado - diametro, lado - diametro, diametro, diametro);
        using (var branco = new SolidBrush(Color.White))
        {
            g.FillEllipse(branco, ponto);
        }

        ponto.Inflate(-borda, -borda);
        using var pincel = new SolidBrush(cor);
        g.FillEllipse(pincel, ponto);
        return imagem;
    }

    /// <summary>Grava um .ico com um PNG por tamanho (o formato que o Windows aceita desde o Vista).</summary>
    internal static void GravarIco(Stream destino, IReadOnlyList<int> lados, Func<int, Bitmap> desenhar)
    {
        var imagens = new List<byte[]>();
        foreach (int lado in lados)
        {
            using Bitmap imagem = desenhar(lado);
            using var png = new MemoryStream();
            imagem.Save(png, ImageFormat.Png);
            imagens.Add(png.ToArray());
        }

        using var saida = new BinaryWriter(destino, System.Text.Encoding.UTF8, leaveOpen: true);
        saida.Write((ushort)0);
        saida.Write((ushort)1);
        saida.Write((ushort)lados.Count);
        int deslocamento = 6 + 16 * lados.Count;
        for (int i = 0; i < lados.Count; i++)
        {
            saida.Write((byte)(lados[i] >= 256 ? 0 : lados[i]));
            saida.Write((byte)(lados[i] >= 256 ? 0 : lados[i]));
            saida.Write((byte)0);
            saida.Write((byte)0);
            saida.Write((ushort)1);
            saida.Write((ushort)32);
            saida.Write(imagens[i].Length);
            saida.Write(deslocamento);
            deslocamento += imagens[i].Length;
        }

        foreach (byte[] imagem in imagens)
        {
            saida.Write(imagem);
        }
    }
}
