namespace Biason.Agent.Comum;

/// <summary>
/// Grava um arquivo inteiro de uma vez (plano, S8): escreve num temporário da mesma pasta, força para o disco e troca
/// pelo nome final. Quem lê vê o arquivo antigo ou o novo, nunca um pedaço.
/// </summary>
public static class ArquivoAtomico
{
    public static void Gravar(string caminho, ReadOnlySpan<byte> conteudo)
    {
        string pasta = Path.GetDirectoryName(Path.GetFullPath(caminho))
            ?? throw new ArgumentException("caminho sem pasta", nameof(caminho));
        Directory.CreateDirectory(pasta);
        string temporario = Path.Combine(pasta, $".{Path.GetFileName(caminho)}.{Guid.NewGuid():N}.tmp");
        try
        {
            using (var arquivo = new FileStream(temporario, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                arquivo.Write(conteudo);
                arquivo.Flush(flushToDisk: true);
            }

            File.Move(temporario, caminho, overwrite: true);
        }
        finally
        {
            if (File.Exists(temporario))
            {
                File.Delete(temporario);
            }
        }
    }

    public static void GravarTexto(string caminho, string texto)
    {
        Gravar(caminho, System.Text.Encoding.UTF8.GetBytes(texto));
    }
}
