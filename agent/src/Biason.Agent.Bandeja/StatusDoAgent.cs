using System.Globalization;
using System.Text.Json;

namespace Biason.Agent.Bandeja;

public enum Sinal
{
    Ok,
    Atencao,
    Problema,
    Parado,
}

/// <summary>O que o ícone mostra, lido do <c>status.json</c> que o núcleo grava (público, sem segredo).</summary>
public sealed record StatusDoAgent
{
    public const string Arquivo = @"C:\ProgramData\Portal Biason\status\status.json";

    /// <summary>O núcleo regrava o arquivo a cada sinal de vida (30 s); sem mudar por isto, ele parou de dar notícia.</summary>
    public static readonly TimeSpan SemNoticiaDepoisDe = TimeSpan.FromMinutes(3);

    public string Situacao { get; init; } = "";

    public string Mensagem { get; init; } = "";

    public string? Codigo { get; init; }

    public string? Maquina { get; init; }

    public string? Identidade { get; init; }

    public string? Portal { get; init; }

    /// <summary>O Agent no Portal: a janela da máquina abre a página dele.</summary>
    public string? AgentId { get; init; }

    public string? Versao { get; init; }

    public DateTimeOffset? UltimoSinal { get; init; }

    public DateTimeOffset? ConectadoDesde { get; init; }

    public DateTimeOffset? AtualizadoEm { get; init; }

    public bool Existe { get; init; } = true;

    public static StatusDoAgent Ler(string arquivo = Arquivo)
    {
        try
        {
            using var leitura = new FileStream(arquivo, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
            using JsonDocument documento = JsonDocument.Parse(leitura);
            JsonElement raiz = documento.RootElement;
            return new StatusDoAgent
            {
                Situacao = Texto(raiz, "situacao") ?? "",
                Mensagem = Texto(raiz, "mensagem") ?? "",
                Codigo = Texto(raiz, "codigo_de_conferencia"),
                Maquina = Texto(raiz, "nome_da_maquina"),
                Identidade = Texto(raiz, "identidade"),
                Portal = Texto(raiz, "portal"),
                AgentId = Texto(raiz, "agent_id"),
                Versao = Texto(raiz, "versao"),
                UltimoSinal = Hora(Texto(raiz, "ultimo_sinal")),
                ConectadoDesde = Hora(Texto(raiz, "conectado_desde")),
                AtualizadoEm = Hora(Texto(raiz, "atualizado_em")),
            };
        }
        catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or JsonException)
        {
            return new StatusDoAgent { Existe = false, Situacao = "sem_status", Mensagem = "O Portal Biason não está rodando nesta máquina." };
        }
    }

    /// <summary>O núcleo parou de regravar o status (serviço parado ou travado).</summary>
    public bool SemNoticia(DateTimeOffset agora) =>
        Existe && Situacao != "parado" && AtualizadoEm is { } quando && agora - quando > SemNoticiaDepoisDe;

    public Sinal SinalEm(DateTimeOffset agora)
    {
        if (!Existe || Situacao == "parado" || SemNoticia(agora))
        {
            return Sinal.Parado;
        }

        return Situacao switch
        {
            "conectado" => Sinal.Ok,
            "recusado" or "revogado" or "quarentena" or "desabilitado" or "protocolo_incompativel" or "erro" => Sinal.Problema,
            _ => Sinal.Atencao,
        };
    }

    /// <summary>A situação em poucas palavras, para o ícone e o título da janela.</summary>
    public string TituloEm(DateTimeOffset agora)
    {
        if (!Existe)
        {
            return "Portal Biason não está rodando";
        }

        if (SemNoticia(agora))
        {
            return "Sem notícias do Agent";
        }

        return Situacao switch
        {
            "conectado" => "Conectado ao Portal",
            "pendente" => "Aguardando aprovação",
            "cadastrando" => "Pedindo o cadastro",
            "conectando" => "Conectando",
            "iniciando" => "Iniciando",
            "sem_conexao" => "Sem conexão com o Portal",
            "recusado" => "Cadastro recusado",
            "quarentena" => "Em quarentena",
            "revogado" => "Revogado no Portal",
            "desabilitado" => "Desabilitado no Portal",
            "substituido" => "Outra máquina com esta identidade",
            "protocolo_incompativel" => "Versão incompatível com o Portal",
            "parado" => "Agent parado",
            "atualizando" => "Atualizando o Portal Biason",
            _ => "Com erro",
        };
    }

    private static string? Texto(JsonElement raiz, string campo) =>
        raiz.TryGetProperty(campo, out JsonElement valor) && valor.ValueKind == JsonValueKind.String ? valor.GetString() : null;

    private static DateTimeOffset? Hora(string? texto) =>
        DateTimeOffset.TryParse(texto, CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out DateTimeOffset hora) ? hora : null;
}
