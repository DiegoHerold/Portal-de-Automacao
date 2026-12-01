using System.ComponentModel;
using System.Runtime.InteropServices;
using Biason.Agent.Comum.Sessao;
using Microsoft.Win32.SafeHandles;

namespace Biason.Agent.Session;

/// <summary>Não lançou: <see cref="Codigo"/> é um de <see cref="CodigosDeFalha"/> e vai no <c>falhou</c>.</summary>
internal sealed class RecusaDoLancamento : Exception
{
    public RecusaDoLancamento()
        : this(CodigosDeFalha.FalhaAoCriar, "")
    {
    }

    public RecusaDoLancamento(string mensagem)
        : this(CodigosDeFalha.FalhaAoCriar, mensagem)
    {
    }

    public RecusaDoLancamento(string mensagem, Exception interna)
        : base(mensagem, interna)
    {
        Codigo = CodigosDeFalha.FalhaAoCriar;
    }

    public RecusaDoLancamento(string codigo, string detalhe)
        : base(detalhe)
    {
        Codigo = codigo;
    }

    public string Codigo { get; }
}

/// <summary>
/// Defesa em profundidade: o host só lança executável que, depois de resolvidas junções e links, fica dentro de uma
/// das pastas permitidas (ou é um dos arquivos permitidos). O núcleo já confere; o host confere de novo, por conta
/// própria.
/// </summary>
internal sealed class PastasPermitidas
{
    private readonly IReadOnlyList<string> _raizes;

    public PastasPermitidas(IEnumerable<string> raizes)
    {
        _raizes = [.. raizes];
    }

    /// <summary>
    /// Abre o executável (sem deixar escrever nem apagar enquanto o handle estiver aberto) e devolve o caminho real.
    /// Recusa com <see cref="CodigosDeFalha.ForaDasPastasPermitidas"/> ou <see cref="CodigosDeFalha.ExecutavelNaoEncontrado"/>.
    /// </summary>
    public (SafeFileHandle Aberto, string CaminhoReal) Conferir(string executavel)
    {
        if (!CaminhoBemFormado(executavel))
        {
            throw new RecusaDoLancamento(CodigosDeFalha.ForaDasPastasPermitidas, "caminho do executável não é absoluto e simples");
        }

        SafeFileHandle aberto = Nativo.CreateFileW(
            executavel,
            Nativo.GenericRead,
            Nativo.FileShareRead,
            IntPtr.Zero,
            Nativo.OpenExisting,
            0,
            IntPtr.Zero);
        if (aberto.IsInvalid)
        {
            int erro = Marshal.GetLastPInvokeError();
            aberto.Dispose();
            throw new RecusaDoLancamento(CodigosDeFalha.ExecutavelNaoEncontrado, $"não deu para abrir o executável ({new Win32Exception(erro).Message})");
        }

        try
        {
            string real = CaminhoReal(aberto)
                ?? throw new RecusaDoLancamento(CodigosDeFalha.ForaDasPastasPermitidas, "o executável não está num disco local");
            if (!Permitido(real))
            {
                throw new RecusaDoLancamento(CodigosDeFalha.ForaDasPastasPermitidas, "o executável está fora das pastas permitidas");
            }

            return (aberto, real);
        }
        catch
        {
            aberto.Dispose();
            throw;
        }
    }

    /// <summary>O caminho real está dentro de uma raiz permitida (raízes resolvidas na hora: podem ser junções).</summary>
    public bool Permitido(string caminhoReal)
    {
        foreach (string raiz in _raizes)
        {
            (string? real, bool pasta) = ResolverRaiz(raiz);
            if (real is null)
            {
                continue;
            }

            if (pasta)
            {
                string prefixo = real.TrimEnd('\\') + "\\";
                if (caminhoReal.StartsWith(prefixo, StringComparison.OrdinalIgnoreCase))
                {
                    return true;
                }
            }
            else if (string.Equals(caminhoReal, real, StringComparison.OrdinalIgnoreCase))
            {
                return true;
            }
        }

        return false;
    }

    /// <summary>Absoluto com letra de disco, sem <c>.</c> nem <c>..</c>, sem UNC, sem prefixo de dispositivo e sem fluxo alternativo.</summary>
    internal static bool CaminhoBemFormado(string caminho)
    {
        if (string.IsNullOrWhiteSpace(caminho) || caminho.Length > 32000)
        {
            return false;
        }

        if (caminho.Length < 3 || !char.IsAsciiLetter(caminho[0]) || caminho[1] != ':' || caminho[2] != '\\')
        {
            return false;
        }

        if (caminho.IndexOfAny(['/', '"', '<', '>', '|', '?', '*', '\0'], 2) >= 0 || caminho.IndexOf(':', 2) >= 0)
        {
            return false;
        }

        foreach (string parte in caminho[3..].Split('\\'))
        {
            if (parte.Length == 0 || parte == "." || parte == ".." || parte.EndsWith('.') || parte.EndsWith(' '))
            {
                return false;
            }
        }

        return true;
    }

    /// <summary>O caminho final do handle (junções e links resolvidos), sem o <c>\\?\</c>; <c>null</c> se não for disco local.</summary>
    internal static unsafe string? CaminhoReal(SafeFileHandle aberto)
    {
        char[] buffer = new char[1024];
        while (true)
        {
            uint tamanho;
            fixed (char* inicio = buffer)
            {
                tamanho = Nativo.GetFinalPathNameByHandleW(aberto, inicio, (uint)buffer.Length, 0);
            }

            if (tamanho == 0)
            {
                throw new Win32Exception(Marshal.GetLastPInvokeError(), "GetFinalPathNameByHandle");
            }

            if (tamanho >= buffer.Length)
            {
                buffer = new char[tamanho + 1];
                continue;
            }

            string caminho = new(buffer, 0, (int)tamanho);
            if (caminho.StartsWith(@"\\?\UNC\", StringComparison.OrdinalIgnoreCase))
            {
                return null;
            }

            if (caminho.StartsWith(@"\\?\", StringComparison.Ordinal))
            {
                caminho = caminho[4..];
            }

            return caminho.Length >= 3 && caminho[1] == ':' ? caminho : null;
        }
    }

    private static (string? Real, bool Pasta) ResolverRaiz(string raiz)
    {
        if (!CaminhoBemFormado(raiz.TrimEnd('\\')) && !(raiz.Length == 3 && raiz[1] == ':'))
        {
            return (null, false);
        }

        bool pasta = Directory.Exists(raiz);
        if (!pasta && !File.Exists(raiz))
        {
            return (null, false);
        }

        using SafeFileHandle aberto = Nativo.CreateFileW(
            raiz,
            Nativo.FileReadAttributes,
            Nativo.FileShareRead | Nativo.FileShareWrite,
            IntPtr.Zero,
            Nativo.OpenExisting,
            Nativo.FileFlagBackupSemantics,
            IntPtr.Zero);
        if (aberto.IsInvalid)
        {
            return (null, false);
        }

        try
        {
            return (CaminhoReal(aberto), pasta);
        }
        catch (Win32Exception)
        {
            return (null, false);
        }
    }
}
