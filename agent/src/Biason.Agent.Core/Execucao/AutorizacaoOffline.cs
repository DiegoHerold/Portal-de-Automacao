using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca;
using Biason.Agent.Confianca.Json;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Execucao;

internal sealed record ContextoOffline(
    string Portal, string Agent, string Maquina, string Operador, string Sid,
    string Automacao, string Versao, string ManifestoSha256, string PacoteSha256,
    string Runtime, string VersaoDoRuntime, string RuntimeSha256, long SequenciaDeRevogacao);

internal sealed record InicioOfflineValidado(Guid Autorizacao, string Tentativa, DateTimeOffset LimiteDaExecucao);

internal static class AutorizacaoOffline
{
    private static readonly byte[] Dominio = Encoding.UTF8.GetBytes("biason.execution-offline.v1\0");
    private static readonly TimeSpan LimiteDoInicio = TimeSpan.FromMinutes(15);
    private static readonly TimeSpan LimiteDaExecucao = TimeSpan.FromMinutes(3);
    private static readonly string[] IdentificadoresDoCommit =
        ["execution_offer_id", "execution_id", "execution_attempt_id", "task_execution_id", "lease_id", "lease_expires_at"];

    // A chave e a hora devem vir da delegação de despacho verificada e da referência autenticada do Portal.
    public static InicioOfflineValidado? Validar(JsonObject commit, ChavePublicaP256 chaveDeDespacho,
        ContextoOffline contexto, ReadOnlySpan<byte> entradas, DateTimeOffset agora)
    {
        try
        {
            return ValidarConteudo(commit, chaveDeDespacho, contexto, entradas, agora);
        }
        catch (PublicacaoRecusada)
        {
            return null;
        }
    }

    private static InicioOfflineValidado? ValidarConteudo(JsonObject commit, ChavePublicaP256 chaveDeDespacho,
        ContextoOffline contexto, ReadOnlySpan<byte> entradas, DateTimeOffset agora)
    {
        if (commit["offline_authorization"] is not JsonObject envelope
            || envelope["authorization"] is not JsonObject dados
            || envelope["signature"] is not JsonObject assinatura
            || P.Texto(assinatura, "algorithm") != "ES256"
            || P.Texto(assinatura, "key_id") != chaveDeDespacho.KeyId
            || P.Texto(assinatura, "value") is not { } valor)
            return null;

        if (!chaveDeDespacho.AssinaturaEs256Confere([.. Dominio, .. Jcs.Canonicalizar(Encoding.UTF8.GetBytes(dados.ToJsonString()))], valor))
            return null;

        if (P.Texto(dados, "scope") != "execute_offline"
            || dados["schema_version"] is not JsonValue versao || !versao.TryGetValue(out int numero) || numero != 1
            || dados["revocation_sequence"] is not JsonValue seq || !seq.TryGetValue(out long sequencia)
            || sequencia != contexto.SequenciaDeRevogacao || sequencia < 0
            || !Guid.TryParseExact(P.Texto(dados, "authorization_id"), "D", out Guid id) || id == Guid.Empty
            || string.IsNullOrWhiteSpace(P.Texto(dados, "reservation_id"))
            || IdentificadoresDoCommit.Any(campo => string.IsNullOrWhiteSpace(P.Texto(commit, campo)) || P.Texto(commit, campo) != P.Texto(dados, campo)))
            return null;

        (string Campo, string Valor)[] vinculos =
        [
            ("portal_id", contexto.Portal), ("agent_id", contexto.Agent), ("machine_id", contexto.Maquina),
            ("operator_id", contexto.Operador), ("operator_windows_sid", contexto.Sid),
            ("automation_key", contexto.Automacao), ("automation_version", contexto.Versao),
            ("manifest_sha256", contexto.ManifestoSha256), ("package_sha256", contexto.PacoteSha256),
            ("runtime_key", contexto.Runtime), ("runtime_version", contexto.VersaoDoRuntime),
            ("runtime_sha256", contexto.RuntimeSha256),
            ("input_sha256", Convert.ToHexStringLower(SHA256.HashData(Jcs.Canonicalizar(entradas))))
        ];
        if (contexto.Automacao is not ("teste-agent-ok" or "teste-agent-cancelamento")
            || vinculos.Any(vinculo => string.IsNullOrWhiteSpace(vinculo.Valor) || P.Texto(dados, vinculo.Campo) != vinculo.Valor))
            return null;

        var emitida = LerInstante(dados, "issued_at");
        var permitida = LerInstante(dados, "not_before");
        var iniciarAte = LerInstante(dados, "start_before");
        var executarAte = LerInstante(dados, "lease_expires_at");
        if (emitida is null || permitida is null || iniciarAte is null || executarAte is null
            || emitida > permitida || permitida > agora || agora >= iniciarAte
            || iniciarAte - emitida > LimiteDoInicio || executarAte - iniciarAte > LimiteDaExecucao
            || executarAte - agora < LimiteDaExecucao)
            return null;

        return new(id, P.Texto(commit, "execution_attempt_id")!, executarAte.Value);
    }

    private static DateTimeOffset? LerInstante(JsonObject dados, string campo) =>
        DateTimeOffset.TryParseExact(P.Texto(dados, campo), ["yyyy-MM-dd'T'HH:mm:ss'Z'", "yyyy-MM-dd'T'HH:mm:ss.FFFFFFF'Z'"],
            CultureInfo.InvariantCulture, DateTimeStyles.AssumeUniversal, out var instante) ? instante : null;
}
