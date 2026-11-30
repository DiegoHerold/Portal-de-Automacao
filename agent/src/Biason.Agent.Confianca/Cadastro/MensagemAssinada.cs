using System.Text;

namespace Biason.Agent.Confianca.Cadastro;

/// <summary>
/// A mensagem que o Agent assina para abrir a sessão (<c>contracts/enrollment/v1</c>, "Mensagem assinada"):
/// <c>portal-automacoes/agent/1|{agent_id}|{agent_instance_id}|{challenge_id}|{nonce}</c>, em UTF-8, sem quebra
/// de linha no fim. A assinatura dela é ECDSA P-256 com SHA-256 em DER (não P1363, como na publicação).
/// </summary>
public static class MensagemAssinada
{
    public const string Prefixo = "portal-automacoes/agent/1";

    public static string Montar(string agentId, string agentInstanceId, string challengeId, string nonce)
    {
        ConferirCampo(agentId, nameof(agentId));
        ConferirCampo(agentInstanceId, nameof(agentInstanceId));
        ConferirCampo(challengeId, nameof(challengeId));
        ConferirCampo(nonce, nameof(nonce));
        return $"{Prefixo}|{agentId}|{agentInstanceId}|{challengeId}|{nonce}";
    }

    public static byte[] MontarBytes(string agentId, string agentInstanceId, string challengeId, string nonce)
    {
        string mensagem = Montar(agentId, agentInstanceId, challengeId, nonce);
        return Encoding.UTF8.GetBytes(mensagem);
    }

    // Os formatos de id e de nonce não têm '|'; um campo com '|' mudaria o que a assinatura cobre.
    private static void ConferirCampo(string valor, string nome)
    {
        ArgumentException.ThrowIfNullOrEmpty(valor, nome);
        if (valor.Contains('|'))
        {
            throw new ArgumentException("o campo não pode ter '|'", nome);
        }
    }
}
