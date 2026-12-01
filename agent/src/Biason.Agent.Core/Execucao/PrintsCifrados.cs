using System.Security.Cryptography;
using System.Text;

namespace Biason.Agent.Core.Execucao;

/// <summary>
/// As imagens dos passos de uma tentativa (plano, seção 7.4, item 6): o SDK manda os bytes pelo canal, o núcleo cifra
/// (AES-256-GCM, chave aleatória que só existe na memória desta tentativa) e grava em <c>cifrados\&lt;tentativa&gt;\</c>,
/// fora da pasta que a conta da automação alcança. Na hora do envio, abre na memória, manda ao Portal e apaga. Nenhum
/// print fica em claro no disco; se o núcleo cair, o que sobrou é ilegível e é apagado na limpeza.
/// </summary>
public sealed class PrintsCifrados : IDisposable
{
    /// <summary>Maior imagem aceita (o SDK reduz antes: um print de tela em JPEG tem poucas centenas de KB).</summary>
    public const int MaximoDaImagem = 4 * 1024 * 1024;

    private const int TamanhoDoNonce = 12;
    private const int TamanhoDaEtiqueta = 16;
    private readonly byte[] _chave = RandomNumberGenerator.GetBytes(32);

    public PrintsCifrados(string pasta)
    {
        Pasta = pasta;
    }

    public string Pasta { get; }

    public static bool IdValido(string? id) =>
        id is { Length: > 0 and <= 80 } && id.All(c => char.IsAsciiLetterOrDigit(c) || c is '_' or '-');

    /// <summary>Grava a imagem cifrada. Só JPEG (o SDK manda assim) e até <see cref="MaximoDaImagem"/>.</summary>
    public void Guardar(string id, ReadOnlySpan<byte> jpeg)
    {
        if (!IdValido(id))
        {
            throw new ArgumentException("id de imagem fora do formato", nameof(id));
        }

        if (jpeg.Length is < 4 or > MaximoDaImagem || jpeg[0] != 0xFF || jpeg[1] != 0xD8)
        {
            throw new ArgumentException("a imagem não é um JPEG dentro do limite", nameof(jpeg));
        }

        byte[] nonce = RandomNumberGenerator.GetBytes(TamanhoDoNonce);
        byte[] cifrado = new byte[jpeg.Length];
        byte[] etiqueta = new byte[TamanhoDaEtiqueta];
        using (var aes = new AesGcm(_chave, TamanhoDaEtiqueta))
        {
            aes.Encrypt(nonce, jpeg, cifrado, etiqueta, Encoding.ASCII.GetBytes(id));
        }

        Directory.CreateDirectory(Pasta);
        string destino = Caminho(id);
        string temporario = destino + ".tmp";
        using (var arquivo = new FileStream(temporario, FileMode.Create, FileAccess.Write, FileShare.None))
        {
            arquivo.Write(nonce);
            arquivo.Write(etiqueta);
            arquivo.Write(cifrado);
        }

        File.Move(temporario, destino, overwrite: true);
    }

    /// <summary>A imagem aberta, na memória; <c>null</c> se não foi guardada (ou não confere: foi trocada no disco).</summary>
    public byte[]? Abrir(string id)
    {
        if (!IdValido(id) || !File.Exists(Caminho(id)))
        {
            return null;
        }

        byte[] tudo = File.ReadAllBytes(Caminho(id));
        if (tudo.Length < TamanhoDoNonce + TamanhoDaEtiqueta)
        {
            return null;
        }

        byte[] jpeg = new byte[tudo.Length - TamanhoDoNonce - TamanhoDaEtiqueta];
        try
        {
            using var aes = new AesGcm(_chave, TamanhoDaEtiqueta);
            aes.Decrypt(
                tudo.AsSpan(0, TamanhoDoNonce),
                tudo.AsSpan(TamanhoDoNonce + TamanhoDaEtiqueta),
                tudo.AsSpan(TamanhoDoNonce, TamanhoDaEtiqueta),
                jpeg,
                Encoding.ASCII.GetBytes(id));
            return jpeg;
        }
        catch (AuthenticationTagMismatchException)
        {
            return null;
        }
    }

    public void Apagar(string id)
    {
        if (IdValido(id))
        {
            File.Delete(Caminho(id));
        }
    }

    public void Dispose()
    {
        CryptographicOperations.ZeroMemory(_chave);
        try
        {
            if (Directory.Exists(Pasta))
            {
                Directory.Delete(Pasta, recursive: true);
            }
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException)
        {
            // Fica para a próxima limpeza; ilegível sem a chave, que já foi zerada.
        }
    }

    private string Caminho(string id) => Path.Combine(Pasta, $"{id}.bin");
}
