using System.Net;
using System.Text.Json.Nodes;
using Biason.Agent.Core.Identidade;

namespace Biason.Agent.Core.Portal;

public enum SituacaoDaSessao
{
    Pendente,
    Aprovada,
    Recusada,
    Quarentena,
    Revogada,

    /// <summary>Aprovado, mas desabilitado no Portal (<c>403 AGENT_DISABLED</c>): sem token até alguém habilitar.</summary>
    Desabilitada,
}

/// <summary>A sessão que o Portal devolveu. Só <see cref="SituacaoDaSessao.Aprovada"/> traz token.</summary>
public sealed record Sessao(
    SituacaoDaSessao Situacao,
    string AgentId,
    string Identidade,
    string? Token,
    DateTimeOffset? ValidaAte,
    string? MachineId);

/// <summary>O Portal recusou o pedido (o corpo não diz o motivo; a auditoria do Portal diz).</summary>
public sealed class RecusaDoPortal : Exception
{
    public RecusaDoPortal(string rota, HttpStatusCode status)
        : base($"{rota}: HTTP {(int)status}")
    {
        Rota = rota;
        Status = status;
    }

    public string Rota { get; }

    public HttpStatusCode Status { get; }
}

/// <summary>Cadastro e sessão por desafio assinado (<c>contracts/enrollment/v1</c>).</summary>
public sealed class RotasDoCadastro
{
    private readonly PortalHttps _portal;

    public RotasDoCadastro(PortalHttps portal)
    {
        _portal = portal;
    }

    /// <summary><c>POST /enrollment</c>: pedido pendente. A mesma chave com pedido pendente recebe o mesmo pedido.</summary>
    public async Task<Cadastro> CadastrarAsync(
        IdentidadeLocal identidade,
        string nomeDaMaquina,
        string hostname,
        string versao,
        CancellationToken cancelamento)
    {
        var corpo = new JsonObject
        {
            ["machine_name"] = nomeDaMaquina,
            ["hostname"] = hostname,
            ["public_key"] = identidade.Chave.PemPublica,
            ["agent_version"] = versao,
            ["has_tpm"] = identidade.Chave.NoTpm,
            ["installation_id"] = identidade.Estado.InstallationId,
            ["verification_code"] = identidade.Chave.CodigoDeConferencia,
        };
        RespostaDoPortal resposta = await _portal.PostarAsync($"{PortalHttps.Base}/enrollment", corpo, cancelamento);
        if (resposta.Status is not (HttpStatusCode.OK or HttpStatusCode.Created) || resposta.Corpo is null)
        {
            throw new RecusaDoPortal("enrollment", resposta.Status);
        }

        JsonObject pedido = resposta.Corpo;
        string? codigo = Texto(pedido, "verification_code");
        if (codigo != identidade.Chave.CodigoDeConferencia)
        {
            throw new InvalidOperationException("o Portal devolveu um código de conferência diferente do desta máquina");
        }

        return new Cadastro
        {
            AgentId = Texto(pedido, "agent_id") ?? throw new InvalidOperationException("pedido sem agent_id"),
            EnrollmentId = Texto(pedido, "enrollment_id") ?? throw new InvalidOperationException("pedido sem enrollment_id"),
            PedidoVenceEm = Texto(pedido, "expires_at"),
        };
    }

    /// <summary>Desafio → assinatura → sessão, para esta instância do núcleo.</summary>
    public async Task<Sessao> AbrirSessaoAsync(
        IdentidadeLocal identidade,
        string agentId,
        string instancia,
        CancellationToken cancelamento)
    {
        var pedidoDoDesafio = new JsonObject { ["agent_id"] = agentId, ["agent_instance_id"] = instancia };
        RespostaDoPortal desafio = await _portal.PostarAsync($"{PortalHttps.Base}/session/challenge", pedidoDoDesafio, cancelamento);
        if (desafio.Status != HttpStatusCode.OK || desafio.Corpo is null)
        {
            throw new RecusaDoPortal("session/challenge", desafio.Status);
        }

        string challengeId = Texto(desafio.Corpo, "challenge_id") ?? throw new InvalidOperationException("desafio sem id");
        string nonce = Texto(desafio.Corpo, "nonce") ?? throw new InvalidOperationException("desafio sem nonce");
        var pedidoDaSessao = new JsonObject
        {
            ["agent_id"] = agentId,
            ["agent_instance_id"] = instancia,
            ["challenge_id"] = challengeId,
            ["signature"] = identidade.Chave.AssinarDesafio(agentId, instancia, challengeId, nonce),
        };
        RespostaDoPortal resposta = await _portal.PostarAsync($"{PortalHttps.Base}/session", pedidoDaSessao, cancelamento);
        return LerSessao(resposta, agentId);
    }

    /// <summary>A resposta de <c>POST /session</c>: a situação, e o token só quando aprovada.</summary>
    internal static Sessao LerSessao(RespostaDoPortal resposta, string agentId)
    {
        if (resposta.Status == HttpStatusCode.Forbidden && resposta.Corpo is not null && Texto(resposta.Corpo, "codigo") == "AGENT_DISABLED")
        {
            return new Sessao(SituacaoDaSessao.Desabilitada, agentId, "", null, null, null);
        }

        if (resposta.Status != HttpStatusCode.OK || resposta.Corpo is null)
        {
            throw new RecusaDoPortal("session", resposta.Status);
        }

        JsonObject sessao = resposta.Corpo;
        SituacaoDaSessao situacao = Texto(sessao, "status") switch
        {
            "pending" => SituacaoDaSessao.Pendente,
            "approved" => SituacaoDaSessao.Aprovada,
            "refused" => SituacaoDaSessao.Recusada,
            "quarantined" => SituacaoDaSessao.Quarentena,
            "revoked" => SituacaoDaSessao.Revogada,
            var outro => throw new InvalidOperationException($"situação de sessão desconhecida: {outro}"),
        };
        string? token = Texto(sessao, "token");
        if (situacao == SituacaoDaSessao.Aprovada && string.IsNullOrEmpty(token))
        {
            throw new InvalidOperationException("sessão aprovada sem token");
        }

        return new Sessao(
            situacao,
            Texto(sessao, "agent_id") ?? agentId,
            Texto(sessao, "identity") ?? "",
            situacao == SituacaoDaSessao.Aprovada ? token : null,
            Comum.Tempo.Ler(Texto(sessao, "expires_at")),
            Texto(sessao, "machine_id"));
    }

    private static string? Texto(JsonObject objeto, string campo)
    {
        return objeto[campo] is JsonValue valor && valor.TryGetValue(out string? texto) ? texto : null;
    }
}
