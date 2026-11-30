using System.Globalization;
using System.Security.Cryptography;
using Biason.Agent.Confianca.Contrato;
using Biason.Agent.Confianca.Json;

namespace Biason.Agent.Confianca;

/// <summary>
/// Verifica uma publicação assinada (<c>contracts/release/v1/README.md</c>, "Verificação"), sempre na ordem
/// do contrato: com mais de um problema, vale o código do primeiro passo que falha. Recusa com
/// <see cref="PublicacaoRecusada"/>.
/// </summary>
public sealed class VerificadorDePublicacao
{
    private readonly string? _raizPem;
    private readonly TimeProvider _relogio;

    /// <param name="raizPem">A raiz pública pinada (<c>raiz.pem</c>, embutida no Agent); null enquanto a raiz não existe.</param>
    /// <param name="relogio">De onde vem o "agora" da validade da declaração.</param>
    public VerificadorDePublicacao(string? raizPem, TimeProvider relogio)
    {
        ArgumentNullException.ThrowIfNull(relogio);
        _raizPem = raizPem;
        _relogio = relogio;
    }

    /// <summary>A cadeia inteira (passos 1 a 13): declaração, envelope e pacote. Devolve o manifesto verificado.</summary>
    /// <param name="sequenciaVista">A maior sequência de declaração já vista por quem verifica (0 se nenhuma).</param>
    /// <param name="piso">A maior <c>versao_minima</c> já aceita para aquela chave; null para verificar sem piso local.</param>
    public ManifestoVerificado VerificarPublicacao(
        ReadOnlySpan<byte> envelope,
        Stream pacote,
        ReadOnlySpan<byte> declaracao,
        long sequenciaVista,
        string? piso)
    {
        DeclaracaoVerificada declaracaoVerificada = VerificarDeclaracao(declaracao, sequenciaVista);
        ManifestoVerificado manifesto = VerificarManifesto(envelope, declaracaoVerificada, piso);
        VerificarPacote(manifesto, pacote);
        return manifesto;
    }

    /// <summary>Passos 1 a 5: raiz pinada, forma, assinatura da raiz, validade e sequência.</summary>
    public DeclaracaoVerificada VerificarDeclaracao(ReadOnlySpan<byte> documento, long sequenciaVista)
    {
        // 1. Raiz pinada existe e é P-256.
        ChavePublicaP256 raiz = CarregarRaiz();

        // 2. Declaração na forma do contrato.
        ValorJson lido = JsonEstrito.Ler(documento, Limites.BytesDaDeclaracao);
        DeclaracaoLida declaracao = LeitorDaDeclaracao.Ler(lido);

        // 3. Assinada pela raiz pinada.
        if (declaracao.Assinatura.KeyId != raiz.KeyId)
        {
            throw new PublicacaoRecusada(
                CodigoDeRecusa.RaizInvalida,
                $"assinada por {declaracao.Assinatura.KeyId}, a raiz pinada é {raiz.KeyId}");
        }

        byte[] declaracaoJcs = Jcs.Canonicalizar(declaracao.Conteudo);
        if (!raiz.AssinaturaEs256Confere(declaracaoJcs, declaracao.Assinatura.Valor))
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.RaizInvalida, "a assinatura da raiz não confere");
        }

        // 4. Dentro da validade (agora == valida_ate ainda vale).
        DateTimeOffset agora = _relogio.GetUtcNow();
        if (agora > declaracao.ValidaAte)
        {
            string validaAte = declaracao.ValidaAte.ToString("yyyy-MM-dd'T'HH:mm:ss'Z'", CultureInfo.InvariantCulture);
            throw new PublicacaoRecusada(CodigoDeRecusa.DeclaracaoVencida, $"venceu em {validaAte}");
        }

        // 5. Não é mais antiga que a maior já vista (a mesma sequência vale).
        if (declaracao.Sequencia < sequenciaVista)
        {
            throw new PublicacaoRecusada(
                CodigoDeRecusa.DeclaracaoAntiga,
                $"sequência {declaracao.Sequencia}, já vista {sequenciaVista}");
        }

        return new DeclaracaoVerificada(declaracao.Sequencia, declaracao.EmitidaEm, declaracao.ValidaAte, declaracao.Chaves, raiz.KeyId);
    }

    /// <summary>
    /// Passos 6 a 10 contra uma declaração já verificada: forma, chave declarada, papel, assinatura, versão
    /// mínima e piso. Vale se pelo menos uma assinatura de chave declarada, do papel que o tipo exige, confere.
    /// </summary>
    public static ManifestoVerificado VerificarManifesto(ReadOnlySpan<byte> envelope, DeclaracaoVerificada declaracao, string? piso)
    {
        ArgumentNullException.ThrowIfNull(declaracao);
        if (piso is not null && !VersaoSemVer.EhValida(piso))
        {
            throw new ArgumentException($"piso fora do SemVer: {piso}", nameof(piso));
        }

        // 6. Envelope e manifesto na forma do contrato.
        ValorJson lido = JsonEstrito.Ler(envelope, Limites.BytesDoEnvelope);
        EnvelopeLido envelopeLido = LeitorDoEnvelope.Ler(lido);
        Manifesto manifesto = envelopeLido.Manifesto;

        // 7. Alguma assinatura é de chave declarada.
        List<AssinaturaLida> deChaveDeclarada = envelopeLido.Assinaturas
            .Where(assinatura => declaracao.Chaves.ContainsKey(assinatura.KeyId))
            .ToList();
        if (deChaveDeclarada.Count == 0)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.ChaveDesconhecida, "nenhuma assinatura é de chave declarada");
        }

        // 8. Alguma dessas é do papel que o tipo exige.
        Papel papelExigido = manifesto.Tipo.PapelExigido();
        List<AssinaturaLida> doPapel = deChaveDeclarada
            .Where(assinatura => declaracao.Chaves[assinatura.KeyId].Papel == papelExigido)
            .ToList();
        if (doPapel.Count == 0)
        {
            throw new PublicacaoRecusada(
                CodigoDeRecusa.PapelErrado,
                $"tipo {manifesto.Tipo.ParaContrato()} exige chave de papel {papelExigido.ParaContrato()}");
        }

        // 9. Alguma dessas confere com o JCS do manifesto.
        byte[] manifestoJcs = Jcs.Canonicalizar(envelopeLido.ConteudoDoManifesto);
        AssinaturaLida? queConfere = doPapel.FirstOrDefault(
            assinatura => declaracao.Chaves[assinatura.KeyId].ChavePublica.AssinaturaEs256Confere(manifestoJcs, assinatura.Valor));
        if (queConfere is null)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.AssinaturaInvalida, "nenhuma assinatura confere com o manifesto");
        }

        // 10. Não está abaixo da versão mínima do próprio manifesto nem do piso de quem verifica.
        if (VersaoSemVer.Comparar(manifesto.Versao, manifesto.VersaoMinima) < 0)
        {
            throw new PublicacaoRecusada(
                CodigoDeRecusa.AbaixoDoPiso,
                $"versão {manifesto.Versao} abaixo da mínima {manifesto.VersaoMinima}");
        }

        if (piso is not null && VersaoSemVer.Comparar(manifesto.Versao, piso) < 0)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.AbaixoDoPiso, $"versão {manifesto.Versao} abaixo do piso {piso}");
        }

        string digest = Convert.ToHexStringLower(SHA256.HashData(manifestoJcs));
        return new ManifestoVerificado(manifesto, queConfere.KeyId, digest);
    }

    /// <summary>
    /// Passos 11 a 13: tamanho e SHA-256 do pacote antes de abrir (lendo no máximo tamanho + 1 bytes); depois,
    /// se o manifesto lista arquivos, o ZIP tem exatamente esses arquivos, cada um com o tamanho e o SHA-256
    /// declarados. O pacote é lido a partir da posição atual; com lista de arquivos, precisa permitir seek.
    /// </summary>
    public static void VerificarPacote(ManifestoVerificado manifesto, Stream pacote)
    {
        ArgumentNullException.ThrowIfNull(manifesto);
        ArgumentNullException.ThrowIfNull(pacote);
        ConferenciaDoPacote.Conferir(manifesto.Manifesto, pacote);
    }

    /// <summary>Como <see cref="VerificarPacote(ManifestoVerificado, Stream)"/>, a partir do arquivo no disco.</summary>
    public static void VerificarPacote(ManifestoVerificado manifesto, string caminhoDoPacote)
    {
        using FileStream pacote = File.OpenRead(caminhoDoPacote);
        VerificarPacote(manifesto, pacote);
    }

    private ChavePublicaP256 CarregarRaiz()
    {
        if (_raizPem is null)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.RaizInvalida, "raiz não criada");
        }

        try
        {
            return ChavePublicaP256.LerPem(_raizPem);
        }
        catch (ChaveInvalida erro)
        {
            throw new PublicacaoRecusada(CodigoDeRecusa.RaizInvalida, $"raiz pinada: {erro.Message}", erro);
        }
    }
}
