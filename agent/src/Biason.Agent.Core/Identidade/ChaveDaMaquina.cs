using System.Security.AccessControl;
using System.Security.Cryptography;
using System.Security.Principal;
using Biason.Agent.Confianca;
using Biason.Agent.Confianca.Cadastro;

namespace Biason.Agent.Core.Identidade;

/// <summary>A chave ECDSA P-256 da máquina (plano, seção 6). A privada nunca sai daqui.</summary>
public abstract class ChaveDaMaquina : IDisposable
{
    /// <summary>A chave está no TPM: identidade forte. Em software: fraca (D7).</summary>
    public abstract bool NoTpm { get; }

    protected abstract ECDsa Algoritmo { get; }

    public string PemPublica => Algoritmo.ExportSubjectPublicKeyInfoPem();

    public string CodigoDeConferencia
    {
        get
        {
            byte[] spki = Algoritmo.ExportSubjectPublicKeyInfo();
            return Confianca.Cadastro.CodigoDeConferencia.Calcular(ChavePublicaP256.LerSpkiDer(spki));
        }
    }

    /// <summary>ECDSA P-256 com SHA-256, em DER, como <c>contracts/enrollment/v1</c> pede para o desafio.</summary>
    public byte[] AssinarDer(byte[] dados)
    {
        return Algoritmo.SignData(dados, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
    }

    public string AssinarDesafio(string agentId, string agentInstanceId, string challengeId, string nonce)
    {
        byte[] mensagem = MensagemAssinada.MontarBytes(agentId, agentInstanceId, challengeId, nonce);
        return Convert.ToBase64String(AssinarDer(mensagem));
    }

    public abstract void Dispose();
}

/// <summary>
/// Chave no TPM pelo Microsoft Platform Crypto Provider: não sai da máquina, nem copiando o disco. Fica como chave de
/// máquina com permissão só para o serviço do Agent (e SYSTEM e Administradores, para a desinstalação apagar); se o
/// Windows recusar a chave de máquina para a conta do serviço, fica como chave do usuário do serviço.
/// </summary>
public sealed class ChaveNoTpm : ChaveDaMaquina
{
    public const string NomeDoProvedor = "Microsoft Platform Crypto Provider";

    // DACL_SECURITY_INFORMATION: a propriedade "Security Descr" leva só a lista de acesso.
    private const CngPropertyOptions SoADacl = (CngPropertyOptions)0x4;

    private readonly CngKey _chave;
    private readonly ECDsaCng _algoritmo;

    private ChaveNoTpm(CngKey chave, bool deMaquina)
    {
        _chave = chave;
        _algoritmo = new ECDsaCng(chave);
        DeMaquina = deMaquina;
    }

    public override bool NoTpm => true;

    /// <summary>Chave de máquina (a desinstalação apaga como SYSTEM) ou do usuário do serviço.</summary>
    public bool DeMaquina { get; }

    public string Nome => _chave.KeyName ?? "";

    protected override ECDsa Algoritmo => _algoritmo;

    /// <summary>
    /// Cria a chave com nome (persistida). Sem TPM utilizável, todas as tentativas falham e sobe
    /// <see cref="CryptographicException"/>: quem chama cai para a chave em software. (Uma chave temporária, sem nome,
    /// não serve de teste: no .NET 10 o provedor do TPM recusa com NTE_BAD_FLAGS mesmo com TPM.)
    /// </summary>
    public static ChaveNoTpm Criar(string nome, Action<string> avisar)
    {
        try
        {
            return new ChaveNoTpm(CngKey.Create(CngAlgorithm.ECDsaP256, nome, Parametros(maquina: true, comPermissao: true)), deMaquina: true);
        }
        catch (CryptographicException ex)
        {
            avisar($"chave de máquina com permissão só do serviço recusada ({ex.HResult:X8}); tentando sem a permissão própria");
        }

        try
        {
            return new ChaveNoTpm(CngKey.Create(CngAlgorithm.ECDsaP256, nome, Parametros(maquina: true, comPermissao: false)), deMaquina: true);
        }
        catch (CryptographicException ex)
        {
            // Como LocalService, o Windows 11 recusa chave de máquina no TPM (80090010, visto na instalação de aceite).
            avisar($"chave de máquina recusada ({ex.HResult:X8}); usando chave do usuário do serviço, com permissão só do serviço");
        }

        try
        {
            return new ChaveNoTpm(CngKey.Create(CngAlgorithm.ECDsaP256, nome, Parametros(maquina: false, comPermissao: true)), deMaquina: false);
        }
        catch (CryptographicException ex)
        {
            avisar($"chave do usuário com permissão só do serviço recusada ({ex.HResult:X8}); usando a permissão padrão");
        }

        return new ChaveNoTpm(CngKey.Create(CngAlgorithm.ECDsaP256, nome, Parametros(maquina: false, comPermissao: false)), deMaquina: false);
    }

    /// <summary>Abre a chave já criada. <c>null</c> se ela não existe aqui (disco clonado ou TPM limpo).</summary>
    public static ChaveNoTpm? Abrir(string nome, bool deMaquina)
    {
        var provedor = new CngProvider(NomeDoProvedor);
        CngKeyOpenOptions opcoes = deMaquina ? CngKeyOpenOptions.MachineKey : CngKeyOpenOptions.None;
        try
        {
            if (!CngKey.Exists(nome, provedor, opcoes))
            {
                return null;
            }

            return new ChaveNoTpm(CngKey.Open(nome, provedor, opcoes), deMaquina);
        }
        catch (CryptographicException)
        {
            return null;
        }
    }

    /// <summary>Apaga a chave (desinstalação). Devolve se havia o que apagar.</summary>
    public static bool Apagar(string nome, bool deMaquina)
    {
        using ChaveNoTpm? chave = Abrir(nome, deMaquina);
        if (chave is null)
        {
            return false;
        }

        chave._chave.Delete();
        return true;
    }

    private static CngKeyCreationParameters Parametros(bool maquina, bool comPermissao)
    {
        var parametros = new CngKeyCreationParameters
        {
            Provider = new CngProvider(NomeDoProvedor),
            KeyUsage = CngKeyUsages.Signing,
            ExportPolicy = CngExportPolicies.None,
            KeyCreationOptions = maquina ? CngKeyCreationOptions.MachineKey : CngKeyCreationOptions.None,
        };
        if (comPermissao)
        {
            parametros.Parameters.Add(new CngProperty("Security Descr", PermissaoSoDoServico(), SoADacl));
        }

        return parametros;
    }

    /// <summary>SYSTEM e Administradores (para a desinstalação) e quem roda o núcleo: o SID do serviço, se houver.</summary>
    private static byte[] PermissaoSoDoServico()
    {
        using WindowsIdentity atual = WindowsIdentity.GetCurrent();
        SecurityIdentifier dono = SidDoServico(atual) ?? atual.User
            ?? throw new CryptographicException("sem usuário no processo");
        var descritor = new RawSecurityDescriptor($"D:P(A;;GA;;;SY)(A;;GA;;;BA)(A;;GA;;;{dono.Value})");
        byte[] binario = new byte[descritor.BinaryLength];
        descritor.GetBinaryForm(binario, 0);
        return binario;
    }

    /// <summary>O SID do serviço (S-1-5-80-...) que o Windows põe no processo de um serviço com SID próprio.</summary>
    internal static SecurityIdentifier? SidDoServico(WindowsIdentity identidade)
    {
        foreach (IdentityReference grupo in identidade.Groups ?? [])
        {
            if (grupo is SecurityIdentifier sid && sid.Value.StartsWith("S-1-5-80-", StringComparison.Ordinal))
            {
                return sid;
            }
        }

        return null;
    }

    public override void Dispose()
    {
        _algoritmo.Dispose();
        _chave.Dispose();
    }
}

/// <summary>
/// Chave em software (identidade fraca, D7): a privada fica cifrada pelo Windows (DPAPI da máquina) num arquivo da
/// pasta do estado, que só o serviço lê. Copiar o disco copia a identidade: o Portal descobre pelo uso duplicado.
/// </summary>
public sealed class ChaveEmSoftware : ChaveDaMaquina
{
    private static readonly byte[] Entropia = "portal-automacoes/agent-chave/1"u8.ToArray();

    private readonly ECDsa _algoritmo;

    private ChaveEmSoftware(ECDsa algoritmo)
    {
        _algoritmo = algoritmo;
    }

    public override bool NoTpm => false;

    protected override ECDsa Algoritmo => _algoritmo;

    public static ChaveEmSoftware Criar(string arquivo)
    {
        ECDsa algoritmo = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        byte[] privada = algoritmo.ExportPkcs8PrivateKey();
        try
        {
            byte[] cifrada = ProtectedData.Protect(privada, Entropia, DataProtectionScope.LocalMachine);
            Comum.ArquivoAtomico.Gravar(arquivo, cifrada);
        }
        finally
        {
            CryptographicOperations.ZeroMemory(privada);
        }

        return new ChaveEmSoftware(algoritmo);
    }

    /// <summary><c>null</c> se o arquivo não existe ou não abre nesta máquina.</summary>
    public static ChaveEmSoftware? Abrir(string arquivo)
    {
        if (!File.Exists(arquivo))
        {
            return null;
        }

        byte[] privada;
        try
        {
            privada = ProtectedData.Unprotect(File.ReadAllBytes(arquivo), Entropia, DataProtectionScope.LocalMachine);
        }
        catch (CryptographicException)
        {
            return null;
        }

        try
        {
            ECDsa algoritmo = ECDsa.Create();
            algoritmo.ImportPkcs8PrivateKey(privada, out _);
            if (algoritmo.KeySize != 256)
            {
                algoritmo.Dispose();
                return null;
            }

            return new ChaveEmSoftware(algoritmo);
        }
        finally
        {
            CryptographicOperations.ZeroMemory(privada);
        }
    }

    public override void Dispose()
    {
        _algoritmo.Dispose();
    }
}
