using System.Security.Cryptography;
using Biason.Agent.Confianca.Contrato;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca;

/// <summary>
/// Uma versão já preparada no disco (Fase 4): <c>versoes\&lt;v&gt;\</c> com o envelope assinado, a declaração de chaves
/// com que ela foi aceita e a pasta <c>nucleo\</c> extraída do pacote. O vigia confere antes de cada partida (S7: na
/// dúvida, não roda) e o núcleo confere depois de extrair.
/// </summary>
/// <remarks>
/// A cadeia é a mesma da publicação (raiz pinada → declaração → manifesto), com duas diferenças: a validade da
/// declaração conta no momento em que ela foi emitida (versão já aceita não deixa de rodar porque a declaração venceu
/// depois) e não há piso (voltar para a versão anterior, que está no disco e já foi aceita, é permitido; seção 5.4).
/// Em vez do ZIP, confere cada arquivo de <c>nucleo\</c>: exatamente os do manifesto, com o tamanho e o SHA-256
/// declarados, e nenhum a mais.
/// </remarks>
public static class VersaoInstalada
{
    public const string ArquivoDoEnvelope = "manifesto-assinado.json";
    public const string ArquivoDaDeclaracao = "declaracao.json";
    public const string PastaDoNucleo = "nucleo";

    public static ManifestoVerificado Conferir(string pastaDaVersao, string? raizPem, TipoDePublicacao tipo, string chave, string versao)
    {
        ArgumentException.ThrowIfNullOrEmpty(pastaDaVersao);
        byte[] envelope = LerLimitado(Path.Combine(pastaDaVersao, ArquivoDoEnvelope), Limites.BytesDoEnvelope);
        byte[] declaracao = LerLimitado(Path.Combine(pastaDaVersao, ArquivoDaDeclaracao), Limites.BytesDaDeclaracao);

        DeclaracaoLida lida = LeitorDaDeclaracao.Ler(JsonEstrito.Ler(declaracao, Limites.BytesDaDeclaracao));
        var verificador = new VerificadorDePublicacao(raizPem, new RelogioParado(lida.EmitidaEm));
        DeclaracaoVerificada verificada = verificador.VerificarDeclaracao(declaracao, sequenciaVista: 0);
        ManifestoVerificado manifesto = VerificadorDePublicacao.VerificarManifesto(envelope, verificada, piso: null);
        ConferirIdentidade(manifesto.Manifesto, tipo, chave, versao);
        ConferirArquivos(Path.Combine(pastaDaVersao, PastaDoNucleo), manifesto.Manifesto.Arquivos!);
        return manifesto;
    }

    /// <summary>O manifesto é do tipo, da chave e da versão esperados, e lista os arquivos (o do Agent sempre lista).</summary>
    public static void ConferirIdentidade(Manifesto manifesto, TipoDePublicacao tipo, string chave, string versao)
    {
        ArgumentNullException.ThrowIfNull(manifesto);
        if (manifesto.Tipo != tipo || manifesto.Chave != chave || manifesto.Versao != versao)
        {
            throw new PublicacaoRecusada(
                CodigoDeRecusa.ManifestoInvalido,
                $"o manifesto é de {manifesto.Tipo.ParaContrato()} {manifesto.Chave} {manifesto.Versao}, esperado {tipo.ParaContrato()} {chave} {versao}");
        }

        if (manifesto.Arquivos is null || manifesto.Arquivos.Count == 0)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, "o manifesto não lista os arquivos");
        }
    }

    /// <summary>Cada arquivo da pasta, exatamente os do manifesto (caminho com <c>/</c>, tamanho e SHA-256).</summary>
    public static void ConferirArquivos(string pasta, IReadOnlyList<ArquivoDoPacote> arquivos)
    {
        ArgumentNullException.ThrowIfNull(arquivos);
        if (!Directory.Exists(pasta))
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, "a pasta do núcleo não existe");
        }

        if (arquivos.Select(arquivo => arquivo.Caminho).Distinct(StringComparer.OrdinalIgnoreCase).Count() != arquivos.Count)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, "dois arquivos com o mesmo nome no Windows");
        }

        string raiz = Path.GetFullPath(pasta);
        var noDisco = Directory.EnumerateFiles(raiz, "*", SearchOption.AllDirectories)
            .ToDictionary(caminho => Path.GetRelativePath(raiz, caminho).Replace('\\', '/'), StringComparer.OrdinalIgnoreCase);
        var declarados = arquivos.ToDictionary(arquivo => arquivo.Caminho, StringComparer.OrdinalIgnoreCase);
        string? aMais = noDisco.Keys.FirstOrDefault(caminho => !declarados.ContainsKey(caminho));
        if (aMais is not null)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, $"arquivo que o manifesto não lista: {aMais}");
        }

        foreach (ArquivoDoPacote arquivo in arquivos)
        {
            if (!noDisco.TryGetValue(arquivo.Caminho, out string? caminho))
            {
                throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, $"falta {arquivo.Caminho}");
            }

            using FileStream fluxo = File.OpenRead(caminho);
            if (fluxo.Length != arquivo.Tamanho)
            {
                throw new PublicacaoRecusada(CodigoDeRecusa.TamanhoDiferente, $"{arquivo.Caminho}: {fluxo.Length} bytes, declarados {arquivo.Tamanho}");
            }

            string sha256 = Convert.ToHexStringLower(SHA256.HashData(fluxo));
            if (!string.Equals(sha256, arquivo.Sha256, StringComparison.OrdinalIgnoreCase))
            {
                throw new PublicacaoRecusada(CodigoDeRecusa.HashDiferente, $"{arquivo.Caminho}: SHA-256 diferente");
            }
        }
    }

    /// <summary>
    /// Os arquivos da pasta que o manifesto não lista (caminho relativo com <c>/</c>). Só para guardar fora antes de
    /// conferir: <see cref="ConferirArquivos"/> continua recusando qualquer arquivo a mais.
    /// </summary>
    public static IReadOnlyList<string> ArquivosAMais(string pasta, IReadOnlyList<ArquivoDoPacote> arquivos)
    {
        ArgumentNullException.ThrowIfNull(arquivos);
        if (!Directory.Exists(pasta))
        {
            return [];
        }

        string raiz = Path.GetFullPath(pasta);
        var declarados = new HashSet<string>(arquivos.Select(arquivo => arquivo.Caminho), StringComparer.OrdinalIgnoreCase);
        return Directory.EnumerateFiles(raiz, "*", SearchOption.AllDirectories)
            .Select(caminho => Path.GetRelativePath(raiz, caminho).Replace('\\', '/'))
            .Where(relativo => !declarados.Contains(relativo))
            .Order(StringComparer.Ordinal)
            .ToList();
    }

    private static byte[] LerLimitado(string caminho, int limite)
    {
        var info = new FileInfo(caminho);
        if (!info.Exists)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, $"falta {info.Name}");
        }

        if (info.Length > limite)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ManifestoInvalido, $"{info.Name} maior que {limite} bytes");
        }

        return File.ReadAllBytes(caminho);
    }

    /// <summary>O "agora" da conferência da declaração: o momento em que ela foi emitida.</summary>
    private sealed class RelogioParado(DateTimeOffset momento) : TimeProvider
    {
        public override DateTimeOffset GetUtcNow() => momento;
    }
}
