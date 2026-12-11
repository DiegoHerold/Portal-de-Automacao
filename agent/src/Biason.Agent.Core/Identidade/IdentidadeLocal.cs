using System.Security.Cryptography;
using System.Text.Json;
using System.Text.Json.Serialization;
using Biason.Agent.Comum;

namespace Biason.Agent.Core.Identidade;

/// <summary>Onde está a chave e em que pé está o cadastro: <c>estado\identidade.json</c> (sem segredo nenhum).</summary>
public sealed record EstadoDaIdentidade
{
    [JsonPropertyName("versao")]
    public int Versao { get; init; } = 1;

    [JsonPropertyName("installation_id")]
    public required string InstallationId { get; init; }

    [JsonPropertyName("chave")]
    public required ReferenciaDaChave Chave { get; init; }

    [JsonPropertyName("cadastro")]
    public Cadastro? Cadastro { get; init; }
}

public sealed record ReferenciaDaChave
{
    /// <summary><c>tpm</c> ou <c>software</c>.</summary>
    [JsonPropertyName("tipo")]
    public required string Tipo { get; init; }

    [JsonPropertyName("nome")]
    public string? Nome { get; init; }

    [JsonPropertyName("de_maquina")]
    public bool DeMaquina { get; init; }
}

public sealed record Cadastro
{
    [JsonPropertyName("agent_id")]
    public required string AgentId { get; init; }

    [JsonPropertyName("enrollment_id")]
    public required string EnrollmentId { get; init; }

    [JsonPropertyName("pedido_vence_em")]
    public string? PedidoVenceEm { get; init; }

    [JsonPropertyName("machine_id")]
    public string? MachineId { get; init; }
}

/// <summary>
/// A identidade desta máquina: carrega a chave e o cadastro; se não houver (primeira partida) ou se a chave não abrir
/// aqui (disco clonado com TPM, TPM limpo), cria uma nova, que vai precisar de cadastro novo.
/// </summary>
public sealed class IdentidadeLocal : IDisposable
{
    public const string ArquivoDoEstado = "identidade.json";
    public const string ArquivoDaChaveEmSoftware = "chave-software.bin";

    private static readonly JsonSerializerOptions Opcoes = new() { WriteIndented = true };

    private readonly string _pasta;

    private IdentidadeLocal(string pasta, EstadoDaIdentidade estado, ChaveDaMaquina chave)
    {
        _pasta = pasta;
        Estado = estado;
        Chave = chave;
    }

    public EstadoDaIdentidade Estado { get; private set; }

    public ChaveDaMaquina Chave { get; }

    /// <summary>Verdadeiro quando a identidade guardada não abriu e foi preciso criar outra.</summary>
    public bool Recriada { get; private init; }

    public static IdentidadeLocal CarregarOuCriar(string pastaDoEstado, ModoDaIdentidade modo, Registro registro)
    {
        Directory.CreateDirectory(pastaDoEstado);
        string caminho = Path.Combine(pastaDoEstado, ArquivoDoEstado);
        EstadoDaIdentidade? guardado = Ler(caminho);
        if (guardado is not null)
        {
            ChaveDaMaquina? chave = AbrirChave(pastaDoEstado, guardado.Chave);
            if (chave is not null)
            {
                return new IdentidadeLocal(pastaDoEstado, guardado, chave);
            }

            registro.Aviso(
                "identidade.nao_abriu",
                "a chave guardada não abre nesta máquina (disco clonado ou TPM limpo): criando identidade nova, que precisa de cadastro novo",
                new { tipo = guardado.Chave.Tipo, agent_id = guardado.Cadastro?.AgentId });
        }

        IdentidadeLocal nova = Criar(pastaDoEstado, modo, registro);
        return guardado is null ? nova : new IdentidadeLocal(nova._pasta, nova.Estado, nova.Chave) { Recriada = true };
    }

    public void GuardarCadastro(Cadastro? cadastro)
    {
        Estado = Estado with { Cadastro = cadastro };
        Gravar(_pasta, Estado);
    }

    /// <summary>Desinstalação: apaga a chave do TPM, se houver. A pasta inteira é apagada pelo instalador depois.</summary>
    public static bool ApagarChave(string pastaDoEstado)
    {
        EstadoDaIdentidade? guardado = Ler(Path.Combine(pastaDoEstado, ArquivoDoEstado));
        if (guardado?.Chave.Tipo != "tpm" || guardado.Chave.Nome is null)
        {
            return false;
        }

        return ChaveNoTpm.Apagar(guardado.Chave.Nome, guardado.Chave.DeMaquina);
    }

    /// <summary>
    /// Cadastro de novo, pedido na janela da máquina depois de revogado ou recusado: o Portal não aceita a chave antiga
    /// num cadastro novo, então apaga a chave antiga e cria outra, sem cadastro. A instalação continua a mesma: é por ela
    /// que o Portal sugere, na aprovação, a máquina em que este Agent estava. Esta identidade fica inutilizada.
    /// </summary>
    public IdentidadeLocal Recriar(ModoDaIdentidade modo, Registro registro)
    {
        ReferenciaDaChave antiga = Estado.Chave;
        Chave.Dispose();
        if (antiga.Tipo == "tpm" && antiga.Nome is not null)
        {
            try
            {
                ChaveNoTpm.Apagar(antiga.Nome, antiga.DeMaquina);
            }
            catch (CryptographicException ex)
            {
                registro.Aviso("identidade.apagar_antiga", "não deu para apagar a chave antiga do TPM (segue com uma nova)", new { erro = ex.HResult.ToString("X8") });
            }
        }

        // Nome novo: se a antiga não saiu do TPM, a nova não esbarra nela.
        string sufixo = Guid.NewGuid().ToString("N")[..8];
        IdentidadeLocal nova = Criar(_pasta, modo, registro, Estado.InstallationId, sufixo);
        registro.Info("identidade.recriada", "chave nova para o cadastro de novo (mesma instalação)", new { installation_id = Estado.InstallationId });
        return nova;
    }

    private static IdentidadeLocal Criar(string pasta, ModoDaIdentidade modo, Registro registro, string? instalacao = null, string? sufixo = null)
    {
        string installationId = instalacao ?? Guid.NewGuid().ToString();
        ChaveNoTpm? noTpm = null;
        string motivo = "pedido na configuração";
        if (modo == ModoDaIdentidade.Automatico)
        {
            try
            {
                string nome = sufixo is null ? $"PortalBiason-{installationId}" : $"PortalBiason-{installationId}-{sufixo}";
                noTpm = ChaveNoTpm.Criar(nome, aviso => registro.Aviso("identidade.tpm", aviso, new { nome }));
            }
            catch (CryptographicException ex)
            {
                motivo = $"TPM indisponível ({ex.HResult:X8})";
            }
        }

        ChaveDaMaquina chave;
        ReferenciaDaChave referencia;
        if (noTpm is not null)
        {
            chave = noTpm;
            referencia = new ReferenciaDaChave { Tipo = "tpm", Nome = noTpm.Nome, DeMaquina = noTpm.DeMaquina };
            registro.Info("identidade.criada", "chave nova no TPM (identidade forte)", new { de_maquina = noTpm.DeMaquina });
        }
        else
        {
            chave = ChaveEmSoftware.Criar(Path.Combine(pasta, ArquivoDaChaveEmSoftware));
            referencia = new ReferenciaDaChave { Tipo = "software", Nome = ArquivoDaChaveEmSoftware };
            registro.Aviso("identidade.criada", $"chave nova em software (identidade fraca: {motivo})", new { motivo, modo = modo.ToString() });
        }

        var estado = new EstadoDaIdentidade { InstallationId = installationId, Chave = referencia };
        Gravar(pasta, estado);
        return new IdentidadeLocal(pasta, estado, chave);
    }

    private static ChaveDaMaquina? AbrirChave(string pasta, ReferenciaDaChave referencia)
    {
        return referencia.Tipo switch
        {
            "tpm" when referencia.Nome is not null => ChaveNoTpm.Abrir(referencia.Nome, referencia.DeMaquina),
            "software" => ChaveEmSoftware.Abrir(Path.Combine(pasta, ArquivoDaChaveEmSoftware)),
            _ => null,
        };
    }

    private static EstadoDaIdentidade? Ler(string caminho)
    {
        if (!File.Exists(caminho))
        {
            return null;
        }

        try
        {
            return JsonSerializer.Deserialize<EstadoDaIdentidade>(File.ReadAllBytes(caminho), Opcoes);
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private static void Gravar(string pasta, EstadoDaIdentidade estado)
    {
        ArquivoAtomico.Gravar(Path.Combine(pasta, ArquivoDoEstado), JsonSerializer.SerializeToUtf8Bytes(estado, Opcoes));
    }

    public void Dispose()
    {
        Chave.Dispose();
    }
}
