using System.Text.Json;
using System.Text.Json.Serialization;
using Biason.Agent.Comum;

namespace Biason.Agent.Core.Status;

/// <summary>Em que pé o Agent está, como o <c>status.json</c> mostra.</summary>
public enum Situacao
{
    Iniciando,
    Cadastrando,
    Pendente,
    Conectando,
    Conectado,
    SemConexao,
    Recusado,
    Quarentena,
    Revogado,
    Substituido,
    ProtocoloIncompativel,
    Erro,
    Parado,

    /// <summary>Fase 4: o núcleo preparou uma versão nova e saiu para o vigia trocar.</summary>
    Atualizando,

    /// <summary>Aprovado, mas desabilitado no Portal: espera alguém habilitar em Máquinas.</summary>
    Desabilitado,
}

/// <summary>
/// O <c>status\status.json</c> público (plano, seção 10): para quem dá suporte na máquina e para o instalador mostrar o
/// código de conferência. Nunca leva token, chave ou segredo: só o que pode aparecer numa tela.
/// </summary>
public sealed class StatusPublico
{
    public const string Arquivo = "status.json";

    private static readonly JsonSerializerOptions Opcoes = new()
    {
        WriteIndented = true,
        DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    };

    private readonly string _caminho;
    private readonly TimeProvider _relogio;
    private readonly Lock _trava = new();
    private Dados _dados;

    public StatusPublico(string pastaDoStatus, TimeProvider relogio, string versao, Uri portal)
    {
        _caminho = Path.Combine(pastaDoStatus, Arquivo);
        _relogio = relogio;
        _dados = new Dados { Versao = versao, Portal = portal.ToString().TrimEnd('/') };
    }

    public Situacao Atual { get; private set; } = Situacao.Iniciando;

    public void Mudar(Situacao situacao, string mensagem, Action<Dados>? ajustar = null)
    {
        lock (_trava)
        {
            Atual = situacao;
            _dados.Situacao = NomeDa(situacao);
            _dados.Mensagem = mensagem;
            ajustar?.Invoke(_dados);
            Gravar();
        }
    }

    /// <summary>
    /// Regrava o mesmo status com a hora de agora. O ícone acha que o Agent morreu se o arquivo fica parado por mais de
    /// 3 min, e uma espera entre tentativas chega a 5 min: o núcleo renova a cada 15 s, junto da marca de vida.
    /// </summary>
    public void Renovar()
    {
        lock (_trava)
        {
            Gravar();
        }
    }

    public void Ajustar(Action<Dados> ajustar)
    {
        lock (_trava)
        {
            ajustar(_dados);
            Gravar();
        }
    }

    public static string NomeDa(Situacao situacao) => situacao switch
    {
        Situacao.Iniciando => "iniciando",
        Situacao.Cadastrando => "cadastrando",
        Situacao.Pendente => "pendente",
        Situacao.Conectando => "conectando",
        Situacao.Conectado => "conectado",
        Situacao.SemConexao => "sem_conexao",
        Situacao.Recusado => "recusado",
        Situacao.Quarentena => "quarentena",
        Situacao.Revogado => "revogado",
        Situacao.Substituido => "substituido",
        Situacao.ProtocoloIncompativel => "protocolo_incompativel",
        Situacao.Parado => "parado",
        Situacao.Atualizando => "atualizando",
        Situacao.Desabilitado => "desabilitado",
        _ => "erro",
    };

    private void Gravar()
    {
        _dados.AtualizadoEm = Tempo.Formatar(_relogio.GetUtcNow());
        try
        {
            ArquivoAtomico.Gravar(_caminho, JsonSerializer.SerializeToUtf8Bytes(_dados, Opcoes));
        }
        catch (IOException)
        {
            // Sem disco agora: o próximo estado tenta de novo.
        }
        catch (UnauthorizedAccessException)
        {
        }
    }

    public sealed class Dados
    {
        [JsonPropertyName("produto")]
        public string Produto { get; set; } = "Portal Biason";

        [JsonPropertyName("versao")]
        public string Versao { get; set; } = "";

        [JsonPropertyName("situacao")]
        public string Situacao { get; set; } = "iniciando";

        [JsonPropertyName("mensagem")]
        public string Mensagem { get; set; } = "";

        [JsonPropertyName("portal")]
        public string Portal { get; set; } = "";

        [JsonPropertyName("nome_da_maquina")]
        public string? NomeDaMaquina { get; set; }

        [JsonPropertyName("codigo_de_conferencia")]
        public string? CodigoDeConferencia { get; set; }

        [JsonPropertyName("identidade")]
        public string? Identidade { get; set; }

        [JsonPropertyName("agent_id")]
        public string? AgentId { get; set; }

        [JsonPropertyName("machine_id")]
        public string? MachineId { get; set; }

        [JsonPropertyName("instancia")]
        public string? Instancia { get; set; }

        [JsonPropertyName("conectado_desde")]
        public string? ConectadoDesde { get; set; }

        [JsonPropertyName("ultimo_sinal")]
        public string? UltimoSinal { get; set; }

        [JsonPropertyName("ultima_falha")]
        public string? UltimaFalha { get; set; }

        [JsonPropertyName("mensagens_na_fila")]
        public int MensagensNaFila { get; set; }

        [JsonPropertyName("atualizado_em")]
        public string AtualizadoEm { get; set; } = "";
    }
}
