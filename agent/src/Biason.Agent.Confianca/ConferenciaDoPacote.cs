using System.Globalization;
using System.IO.Compression;
using System.Security.Cryptography;

namespace Biason.Agent.Confianca;

/// <summary>Passos 11 a 13 da verificação: o pacote e, se o manifesto lista, cada arquivo do ZIP.</summary>
internal static class ConferenciaDoPacote
{
    private const int TamanhoDoBloco = 1024 * 1024;

    public static void Conferir(Manifesto manifesto, Stream pacote)
    {
        bool temListaDeArquivos = manifesto.Arquivos is not null;
        if (temListaDeArquivos && !pacote.CanSeek)
        {
            throw new ArgumentException("com lista de arquivos, o pacote precisa permitir seek (o ZIP é aberto depois do hash)", nameof(pacote));
        }

        long inicio = pacote.CanSeek ? pacote.Position : 0;

        // 11 e 12. Tamanho e SHA-256 do pacote inteiro, antes de abrir. (Pasta não tem pacote: nada a baixar.)
        PacoteDeclarado declarado = manifesto.Pacote
            ?? throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, "este manifesto não tem pacote (pasta)");
        Leitura leitura = Ler(pacote, declarado.Tamanho, calcularCrc32: false);
        ConferirTamanhoEHash(leitura, declarado.Tamanho, declarado.Sha256, "pacote");

        // 13. Cada arquivo do ZIP, se o manifesto lista.
        if (manifesto.Arquivos is null)
        {
            return;
        }

        pacote.Position = inicio;
        ConferirArquivosDoZip(pacote, manifesto.Arquivos);
    }

    private static void ConferirArquivosDoZip(Stream pacote, IReadOnlyList<ArquivoDoPacote> arquivos)
    {
        Dictionary<string, ArquivoDoPacote> declarados = arquivos.ToDictionary(arquivo => arquivo.Caminho, StringComparer.Ordinal);
        try
        {
            using var zip = new ZipArchive(pacote, ZipArchiveMode.Read, leaveOpen: true);
            List<ZipArchiveEntry> entradas = zip.Entries.Where(entrada => !EhPasta(entrada)).ToList();
            List<string> nomes = entradas.Select(entrada => entrada.FullName).ToList();

            if (nomes.Distinct(StringComparer.Ordinal).Count() != nomes.Count)
            {
                throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, "o ZIP tem nome repetido");
            }

            if (!declarados.Keys.ToHashSet(StringComparer.Ordinal).SetEquals(nomes))
            {
                throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, "os arquivos do ZIP não são exatamente os declarados");
            }

            foreach (ZipArchiveEntry entrada in entradas)
            {
                ConferirEntrada(entrada, declarados[entrada.FullName]);
            }
        }
        catch (Exception erro) when (erro is InvalidDataException or IOException or NotSupportedException)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, "o pacote não abre como o ZIP declarado", erro);
        }
    }

    private static void ConferirEntrada(ZipArchiveEntry entrada, ArquivoDoPacote esperado)
    {
        if (entrada.Length != esperado.Tamanho)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.TamanhoDiferente, $"{entrada.FullName}: tamanho diferente do declarado");
        }

        using Stream conteudo = entrada.Open();
        Leitura leitura = Ler(conteudo, esperado.Tamanho, calcularCrc32: true);
        ConferirTamanho(leitura, esperado.Tamanho, entrada.FullName);

        // O ZipArchive do .NET não confere o CRC-32 ao ler; o zipfile do Python confere e recusa (HASH_DIFERENTE).
        if (leitura.Crc32 != entrada.Crc32)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, $"{entrada.FullName}: CRC-32 diferente do ZIP");
        }

        ConferirHash(leitura, esperado.Sha256, entrada.FullName);
    }

    private static void ConferirTamanhoEHash(Leitura leitura, long tamanho, string sha256, string oQue)
    {
        ConferirTamanho(leitura, tamanho, oQue);
        ConferirHash(leitura, sha256, oQue);
    }

    private static void ConferirTamanho(Leitura leitura, long tamanho, string oQue)
    {
        if (leitura.Lidos != tamanho)
        {
            string lidos = leitura.Lidos > tamanho ? "mais" : leitura.Lidos.ToString(CultureInfo.InvariantCulture);
            throw new PublicacaoRecusada(CodigoDeRecusa.TamanhoDiferente, $"{oQue}: {lidos} bytes, declarado {tamanho}");
        }
    }

    private static void ConferirHash(Leitura leitura, string sha256, string oQue)
    {
        if (leitura.Sha256 != sha256)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, $"{oQue}: SHA-256 diferente do declarado");
        }
    }

    private sealed record Leitura(long Lidos, string Sha256, uint Crc32);

    /// <summary>Lê no máximo <paramref name="tamanho"/> + 1 bytes: o bastante para saber que passou do declarado.</summary>
    private static Leitura Ler(Stream fluxo, long tamanho, bool calcularCrc32)
    {
        long limite = tamanho + 1;
        byte[] bloco = new byte[(int)Math.Min(TamanhoDoBloco, limite)];
        using var sha256 = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        var crc32 = new Crc32();
        long lidos = 0;
        while (lidos < limite)
        {
            int pedidos = (int)Math.Min(bloco.Length, limite - lidos);
            int recebidos = fluxo.Read(bloco, 0, pedidos);
            if (recebidos == 0)
            {
                break;
            }

            sha256.AppendData(bloco, 0, recebidos);
            if (calcularCrc32)
            {
                crc32.Acrescentar(bloco.AsSpan(0, recebidos));
            }

            lidos += recebidos;
        }

        string resumo = Convert.ToHexStringLower(sha256.GetHashAndReset());
        return new Leitura(lidos, resumo, crc32.Valor);
    }

    // Como o zipfile do Python: pasta é a entrada cujo nome termina em '/'.
    private static bool EhPasta(ZipArchiveEntry entrada) => entrada.FullName.EndsWith('/');
}
