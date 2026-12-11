using System.Net.Security;
using System.Security.Authentication;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace Biason.Agent.Core.Dados;

/// <summary>
/// <c>biason-transferencia/1</c> (<c>contracts/dados/v1/README.md</c>, ADR-072): o que os dois Agents combinam. TLS 1.2 ou
/// 1.3 com um certificado ECDSA P-256 feito para a operação; quem recebe só aceita a impressão (SHA-256 do DER) que o
/// Portal repassou. Depois do TLS, uma linha JSON de cada lado e os bytes:
/// <list type="number">
/// <item>quem envia: <c>{"desafio": base64(32 bytes)}\n</c>;</item>
/// <item>quem recebe: <c>{"operacao_id", "prova", "desde"}\n</c>, com <c>prova</c> = hex minúsculo de
/// HMAC-SHA256(chave = os 32 bytes do token, mensagem = os 32 bytes do desafio ‖ UTF-8(operacao_id) ‖ UTF-8(impressão em
/// hex minúsculo)). O token nunca passa na conexão;</item>
/// <item>prova errada: a conexão fecha sem resposta. Certa: <c>{"tamanho", "sha256", "desde"}\n</c> e os bytes de
/// <c>desde</c> até o fim.</item>
/// </list>
/// </summary>
public static class ProtocoloDaTransferencia
{
    public const string Formato = "biason-transferencia/1";

    /// <summary>Porta padrão (<c>porta_de_transferencia</c> da configuração do Agent).</summary>
    public const int PortaPadrao = 47650;

    /// <summary>Linha do protocolo maior que isto fecha a conexão.</summary>
    public const int MaximoDaLinha = 4096;

    public const SslProtocols Protocolos = SslProtocols.Tls12 | SslProtocols.Tls13;

    /// <summary>O token do Portal (base64url de 32 bytes, 43 caracteres) em bytes: a chave do HMAC.</summary>
    public static byte[] ChaveDoToken(string token)
    {
        ArgumentNullException.ThrowIfNull(token);
        string base64 = token.Replace('-', '+').Replace('_', '/') + "=";
        byte[] chave = Convert.FromBase64String(base64);
        if (chave.Length != 32)
        {
            throw new FormatException("o token não tem 32 bytes");
        }

        return chave;
    }

    /// <summary>A prova (hex minúsculo) de quem conhece o token para aquele desafio, operação e certificado.</summary>
    public static string Prova(string token, ReadOnlySpan<byte> desafio, string operacaoId, string impressao)
    {
        byte[] chave = ChaveDoToken(token);
        try
        {
            byte[] operacao = Encoding.UTF8.GetBytes(operacaoId);
            byte[] doCertificado = Encoding.UTF8.GetBytes(impressao.ToLowerInvariant());
            byte[] mensagem = new byte[desafio.Length + operacao.Length + doCertificado.Length];
            desafio.CopyTo(mensagem);
            operacao.CopyTo(mensagem, desafio.Length);
            doCertificado.CopyTo(mensagem, desafio.Length + operacao.Length);
            return Convert.ToHexStringLower(HMACSHA256.HashData(chave, mensagem));
        }
        finally
        {
            CryptographicOperations.ZeroMemory(chave);
        }
    }

    /// <summary>Confere a prova em tempo constante (texto fora do formato também é recusado, no mesmo caminho).</summary>
    public static bool ProvaConfere(string token, ReadOnlySpan<byte> desafio, string operacaoId, string impressao, string? recebida)
    {
        byte[] esperada = Encoding.ASCII.GetBytes(Prova(token, desafio, operacaoId, impressao));
        byte[] dada = new byte[esperada.Length];
        if (recebida is not null)
        {
            Encoding.ASCII.GetBytes(recebida.AsSpan(0, Math.Min(recebida.Length, dada.Length)), dada);
        }

        return CryptographicOperations.FixedTimeEquals(esperada, dada) && recebida?.Length == esperada.Length;
    }

    /// <summary>A impressão de um certificado: SHA-256 do DER, em hex minúsculo.</summary>
    public static string Impressao(X509Certificate certificado)
    {
        ArgumentNullException.ThrowIfNull(certificado);
        return Convert.ToHexStringLower(SHA256.HashData(certificado.GetRawCertData()));
    }

    /// <summary>
    /// O certificado da operação: ECDSA P-256, autoassinado, válido de 5 min atrás até a validade mais 1 h. Sem repositório
    /// de certificados nem direito de administrador: a chave vai para um PFX na memória e volta como chave do usuário do
    /// processo (o SChannel não usa chave efêmera do CNG no lado do servidor). A chave some quando o certificado é
    /// descartado (sem <c>PersistKeySet</c>).
    /// </summary>
    public static X509Certificate2 CriarCertificado(DateTimeOffset agora, DateTimeOffset validade)
    {
        using ECDsa chave = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var pedido = new CertificateRequest("CN=Portal Biason transferencia", chave, HashAlgorithmName.SHA256);
        pedido.CertificateExtensions.Add(new X509BasicConstraintsExtension(false, false, 0, critical: true));
        pedido.CertificateExtensions.Add(new X509KeyUsageExtension(X509KeyUsageFlags.DigitalSignature, critical: true));
        pedido.CertificateExtensions.Add(new X509EnhancedKeyUsageExtension([new Oid("1.3.6.1.5.5.7.3.1")], critical: false));
        DateTimeOffset fim = validade > agora ? validade.AddHours(1) : agora.AddHours(1);
        using X509Certificate2 efemero = pedido.CreateSelfSigned(agora.AddMinutes(-5), fim);
        byte[] pfx = efemero.Export(X509ContentType.Pkcs12);
        try
        {
            return X509CertificateLoader.LoadPkcs12(pfx, null, X509KeyStorageFlags.UserKeySet);
        }
        finally
        {
            CryptographicOperations.ZeroMemory(pfx);
        }
    }

    /// <summary>Opções do TLS de quem recebe: só o certificado com a impressão combinada (a cadeia e o nome não contam).</summary>
    public static SslClientAuthenticationOptions OpcoesDoCliente(string impressaoEsperada) => new()
    {
        TargetHost = "portal-biason-transferencia",
        EnabledSslProtocols = Protocolos,
        CertificateRevocationCheckMode = X509RevocationMode.NoCheck,
        RemoteCertificateValidationCallback = (_, certificado, _, _) =>
            certificado is not null && CryptographicOperations.FixedTimeEquals(
                Encoding.ASCII.GetBytes(Impressao(certificado)), Encoding.ASCII.GetBytes(impressaoEsperada.ToLowerInvariant())),
    };

    public static SslServerAuthenticationOptions OpcoesDoServidor(X509Certificate2 certificado) => new()
    {
        ServerCertificate = certificado,
        EnabledSslProtocols = Protocolos,
        ClientCertificateRequired = false,
        CertificateRevocationCheckMode = X509RevocationMode.NoCheck,
    };

    /// <summary>Uma linha JSON (até <see cref="MaximoDaLinha"/>), lida byte a byte para não engolir os bytes que vêm depois.</summary>
    /// <returns><c>null</c> se a conexão fechou antes do fim da linha.</returns>
    public static async Task<JsonObject?> LerLinhaAsync(Stream fluxo, CancellationToken cancelamento)
    {
        byte[] linha = new byte[MaximoDaLinha];
        byte[] um = new byte[1];
        int tamanho = 0;
        while (true)
        {
            int lidos = await fluxo.ReadAsync(um, cancelamento);
            if (lidos == 0)
            {
                return null;
            }

            if (um[0] == (byte)'\n')
            {
                break;
            }

            if (tamanho == linha.Length)
            {
                throw new InvalidDataException("linha do protocolo grande demais");
            }

            linha[tamanho++] = um[0];
        }

        try
        {
            return JsonNode.Parse(linha.AsSpan(0, tamanho), documentOptions: new JsonDocumentOptions { MaxDepth = 4 }) as JsonObject
                ?? throw new InvalidDataException("a linha do protocolo não é um objeto JSON");
        }
        catch (JsonException ex)
        {
            throw new InvalidDataException("a linha do protocolo não é JSON", ex);
        }
    }

    public static async Task EscreverLinhaAsync(Stream fluxo, JsonObject linha, CancellationToken cancelamento)
    {
        byte[] bytes = Encoding.UTF8.GetBytes(linha.ToJsonString() + "\n");
        await fluxo.WriteAsync(bytes, cancelamento);
        await fluxo.FlushAsync(cancelamento);
    }
}
