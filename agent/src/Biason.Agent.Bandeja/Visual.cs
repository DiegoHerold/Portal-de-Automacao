using System.Drawing.Drawing2D;
using System.Runtime.InteropServices;

namespace Biason.Agent.Bandeja;

/// <summary>Cores e ícones da identidade Biason (<c>docs/design-system.md</c>).</summary>
internal static partial class Visual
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

    private static readonly Dictionary<Sinal, Icon> Icones = [];

    public static Color CorDo(Sinal sinal) => sinal switch
    {
        Sinal.Ok => Ok,
        Sinal.Atencao => Atencao,
        Sinal.Problema => Problema,
        _ => Parado,
    };

    /// <summary>O "P" do Portal Biason num quadrado noite, com um ponto da cor da situação no canto.</summary>
    public static Icon IconeDo(Sinal sinal)
    {
        if (Icones.TryGetValue(sinal, out Icon? pronto))
        {
            return pronto;
        }

        const int lado = 64;
        using var imagem = new Bitmap(lado, lado);
        using (Graphics g = Graphics.FromImage(imagem))
        {
            g.SmoothingMode = SmoothingMode.AntiAlias;
            g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
            g.Clear(Color.Transparent);
            using (GraphicsPath quadrado = Arredondado(new Rectangle(2, 2, lado - 4, lado - 4), 14))
            using (var noite = new SolidBrush(Noite))
            {
                g.FillPath(noite, quadrado);
            }

            using (var fonte = new Font("Segoe UI", 34, FontStyle.Bold, GraphicsUnit.Pixel))
            using (var branco = new SolidBrush(Color.White))
            using (var centro = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
            {
                g.DrawString("P", fonte, branco, new RectangleF(0, -2, lado - 10, lado), centro);
            }

            var ponto = new Rectangle(lado - 28, lado - 28, 26, 26);
            using (var borda = new SolidBrush(Color.White))
            {
                g.FillEllipse(borda, ponto);
            }

            ponto.Inflate(-4, -4);
            using var cor = new SolidBrush(CorDo(sinal));
            g.FillEllipse(cor, ponto);
        }

        IntPtr alca = imagem.GetHicon();
        Icon icone = (Icon)Icon.FromHandle(alca).Clone();
        DestroyIcon(alca);
        Icones[sinal] = icone;
        return icone;
    }

    /// <summary>Só o "P" do Portal Biason, sem o ponto da situação (a faixa da janela mostra a situação ao lado).</summary>
    public static Bitmap Marca(int lado = 64)
    {
        var imagem = new Bitmap(lado, lado);
        using Graphics g = Graphics.FromImage(imagem);
        g.SmoothingMode = SmoothingMode.AntiAlias;
        g.TextRenderingHint = System.Drawing.Text.TextRenderingHint.AntiAliasGridFit;
        g.Clear(Color.Transparent);
        using (GraphicsPath quadrado = Arredondado(new Rectangle(1, 1, lado - 2, lado - 2), lado / 5))
        using (var fundo = new SolidBrush(Marinho))
        {
            g.FillPath(fundo, quadrado);
        }

        using var fonte = new Font("Segoe UI", lado * 0.56F, FontStyle.Bold, GraphicsUnit.Pixel);
        using var branco = new SolidBrush(Color.White);
        using var centro = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center };
        g.DrawString("P", fonte, branco, new RectangleF(0, -lado / 32F, lado, lado), centro);
        return imagem;
    }

    public static GraphicsPath Arredondado(Rectangle area, int raio)
    {
        var caminho = new GraphicsPath();
        int d = raio * 2;
        caminho.AddArc(area.X, area.Y, d, d, 180, 90);
        caminho.AddArc(area.Right - d, area.Y, d, d, 270, 90);
        caminho.AddArc(area.Right - d, area.Bottom - d, d, d, 0, 90);
        caminho.AddArc(area.X, area.Bottom - d, d, d, 90, 90);
        caminho.CloseFigure();
        return caminho;
    }

    [LibraryImport("user32.dll", SetLastError = true)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [return: MarshalAs(UnmanagedType.Bool)]
    private static partial bool DestroyIcon(IntPtr icone);
}
