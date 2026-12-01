using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;

namespace Biason.Agent.Confianca.Tests;

/// <summary>Passos 11 a 13 além dos vetores: limite de leitura, CRC do ZIP, nome repetido e ZIP que não abre.</summary>
public class PacoteTests
{
    private static readonly byte[] Conteudo = Encoding.ASCII.GetBytes("hello world");

    [Fact]
    public void Le_no_maximo_o_tamanho_declarado_mais_um_byte()
    {
        ManifestoVerificado manifesto = ManifestoDoPacote(sha256: new string('0', 64), tamanho: 10, arquivos: null);
        using var pacoteSemFim = new FluxoSemFim();

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => VerificadorDePublicacao.VerificarPacote(manifesto, pacoteSemFim));

        Assert.Equal(CodigoDeRecusa.TamanhoDiferente, recusa.Codigo);
        Assert.Equal(11, pacoteSemFim.Lidos);
    }

    [Fact]
    public void ZIP_que_bate_com_a_lista_e_aceito()
    {
        byte[] zip = CriarZip(("a.txt", Conteudo));
        ManifestoVerificado manifesto = ManifestoDoZip(zip, new ArquivoDoPacote("a.txt", Sha256Hex(Conteudo), Conteudo.Length));

        VerificadorDePublicacao.VerificarPacote(manifesto, new MemoryStream(zip));
    }

    [Fact]
    public void ZIP_com_CRC_errado_e_recusado_mesmo_com_o_conteudo_certo()
    {
        byte[] zip = CriarZip(("a.txt", Conteudo));
        EstragarCrc32(zip);
        ManifestoVerificado manifesto = ManifestoDoZip(zip, new ArquivoDoPacote("a.txt", Sha256Hex(Conteudo), Conteudo.Length));

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => VerificadorDePublicacao.VerificarPacote(manifesto, new MemoryStream(zip)));

        Assert.Equal(CodigoDeRecusa.HashDiferente, recusa.Codigo);
    }

    [Fact]
    public void ZIP_com_nome_repetido_e_recusado()
    {
        byte[] zip = CriarZip(("a.txt", Conteudo), ("a.txt", Conteudo));
        ManifestoVerificado manifesto = ManifestoDoZip(zip, new ArquivoDoPacote("a.txt", Sha256Hex(Conteudo), Conteudo.Length));

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => VerificadorDePublicacao.VerificarPacote(manifesto, new MemoryStream(zip)));

        Assert.Equal(CodigoDeRecusa.HashDiferente, recusa.Codigo);
    }

    [Fact]
    public void Pacote_que_nao_e_ZIP_com_lista_de_arquivos_e_recusado()
    {
        byte[] naoZip = Encoding.ASCII.GetBytes("isto não é um ZIP");
        ManifestoVerificado manifesto = ManifestoDoZip(naoZip, new ArquivoDoPacote("a.txt", Sha256Hex(Conteudo), Conteudo.Length));

        PublicacaoRecusada recusa = Assert.Throws<PublicacaoRecusada>(() => VerificadorDePublicacao.VerificarPacote(manifesto, new MemoryStream(naoZip)));

        Assert.Equal(CodigoDeRecusa.HashDiferente, recusa.Codigo);
    }

    [Fact]
    public void Pacote_pelo_caminho_do_arquivo()
    {
        byte[] zip = CriarZip(("a.txt", Conteudo));
        ManifestoVerificado manifesto = ManifestoDoZip(zip, new ArquivoDoPacote("a.txt", Sha256Hex(Conteudo), Conteudo.Length));
        string caminho = Path.Combine(Path.GetTempPath(), $"biason-agent-teste-{Guid.NewGuid():N}.zip");
        File.WriteAllBytes(caminho, zip);
        try
        {
            VerificadorDePublicacao.VerificarPacote(manifesto, caminho);
        }
        finally
        {
            File.Delete(caminho);
        }
    }

    private static ManifestoVerificado ManifestoDoZip(byte[] zip, params ArquivoDoPacote[] arquivos) =>
        ManifestoDoPacote(Sha256Hex(zip), zip.Length, arquivos);

    private static ManifestoVerificado ManifestoDoPacote(string sha256, long tamanho, IReadOnlyList<ArquivoDoPacote>? arquivos)
    {
        var manifesto = new Manifesto(
            TipoDePublicacao.Automacao,
            "teste",
            "1.0.0",
            "1.0.0",
            DateTimeOffset.UnixEpoch,
            Commit: null,
            new PacoteDeclarado(sha256, tamanho),
            arquivos,
            Dependencias: null,
            Entrada: null);
        return new ManifestoVerificado(manifesto, assinadoPor: "0000000000000000", digestSha256Hex: new string('0', 64));
    }

    private static byte[] CriarZip(params (string Nome, byte[] Conteudo)[] entradas)
    {
        using var saida = new MemoryStream();
        using (var zip = new ZipArchive(saida, ZipArchiveMode.Create, leaveOpen: true))
        {
            foreach ((string nome, byte[] conteudo) in entradas)
            {
                ZipArchiveEntry entrada = zip.CreateEntry(nome, CompressionLevel.NoCompression);
                using Stream escrita = entrada.Open();
                escrita.Write(conteudo);
            }
        }

        return saida.ToArray();
    }

    /// <summary>Troca o CRC-32 no cabeçalho local (offset 14) e no diretório central (offset 16) da primeira entrada.</summary>
    private static void EstragarCrc32(byte[] zip)
    {
        int diretorioCentral = zip.AsSpan().IndexOf("PK\u0001\u0002"u8);
        zip[14] ^= 0xFF;
        zip[diretorioCentral + 16] ^= 0xFF;
    }

    private static string Sha256Hex(byte[] dados) => Convert.ToHexStringLower(SHA256.HashData(dados));

    /// <summary>Um pacote que nunca acaba: conta quantos bytes foram pedidos.</summary>
    private sealed class FluxoSemFim : Stream
    {
        public long Lidos { get; private set; }

        public override bool CanRead => true;

        public override bool CanSeek => false;

        public override bool CanWrite => false;

        public override long Length => throw new NotSupportedException();

        public override long Position
        {
            get => throw new NotSupportedException();
            set => throw new NotSupportedException();
        }

        public override int Read(byte[] buffer, int offset, int count)
        {
            buffer.AsSpan(offset, count).Fill((byte)'A');
            Lidos += count;
            return count;
        }

        public override void Flush()
        {
        }

        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();

        public override void SetLength(long value) => throw new NotSupportedException();

        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }
}
