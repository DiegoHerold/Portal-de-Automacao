using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Nodes;
using Biason.Agent.Confianca;
using Biason.Agent.Confianca.Json;
using Biason.Agent.Core.Execucao;

namespace Biason.Agent.Core.Tests;

public sealed class AutorizacaoOfflineTests
{
    [Fact]
    public void Valida_commit_assinado_e_recusa_alteracoes_e_vencimento()
    {
        using var privada = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        var publica = ChavePublicaP256.LerPem(privada.ExportSubjectPublicKeyInfoPem());
        DateTimeOffset agora = new(2026, 12, 3, 12, 0, 0, TimeSpan.Zero);
        byte[] entrada = """{"itens":[],"parametros":{}}"""u8.ToArray();
        string digest = new('a', 64);
        var contexto = new ContextoOffline("portal", "agent", "maquina", "operador", "S-1-5-18",
            "teste-agent-ok", "1", digest, digest, "python", "1", digest, 2);
        var commit = new JsonObject
        {
            ["execution_offer_id"] = "off_1", ["execution_id"] = "exe_1", ["execution_attempt_id"] = "att_1",
            ["task_execution_id"] = "tsk_1", ["lease_id"] = "lea_1", ["lease_expires_at"] = "2026-12-03T12:18:00Z"
        };
        var dados = (JsonObject)commit.DeepClone();
        dados["authorization_id"] = Guid.NewGuid().ToString("D");
        dados["scope"] = "execute_offline";
        dados["schema_version"] = 1;
        dados["revocation_sequence"] = 2L;
        dados["reservation_id"] = "res_1";
        dados["portal_id"] = "portal";
        dados["agent_id"] = "agent";
        dados["machine_id"] = "maquina";
        dados["operator_id"] = "operador";
        dados["operator_windows_sid"] = "S-1-5-18";
        dados["automation_key"] = "teste-agent-ok";
        dados["automation_version"] = "1";
        dados["manifest_sha256"] = digest;
        dados["package_sha256"] = digest;
        dados["runtime_key"] = "python";
        dados["runtime_version"] = "1";
        dados["runtime_sha256"] = digest;
        dados["input_sha256"] = Convert.ToHexStringLower(SHA256.HashData(Jcs.Canonicalizar(entrada)));
        dados["issued_at"] = "2026-12-03T12:00:00Z";
        dados["not_before"] = "2026-12-03T12:00:00Z";
        dados["start_before"] = "2026-12-03T12:15:00Z";
        byte[] assinado = [.. "biason.execution-offline.v1\0"u8, .. Jcs.Canonicalizar(Encoding.UTF8.GetBytes(dados.ToJsonString()))];
        byte[] assinatura = privada.SignData(assinado, HashAlgorithmName.SHA256, DSASignatureFormat.IeeeP1363FixedFieldConcatenation);
        commit["offline_authorization"] = new JsonObject
        {
            ["authorization"] = dados,
            ["signature"] = new JsonObject
            {
                ["algorithm"] = "ES256", ["key_id"] = publica.KeyId, ["value"] = System.Buffers.Text.Base64Url.EncodeToString(assinatura)
            }
        };

        Assert.Equal("att_1", AutorizacaoOffline.Validar(commit, publica, contexto, entrada, agora)?.Tentativa);
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto with { Sid = "S-1-5-19" }, entrada, agora));
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto with { PacoteSha256 = new string('b', 64) }, entrada, agora));
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto, "{}"u8, agora));
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto, entrada, agora.AddMinutes(15)));
        commit["lease_id"] = "lea_2";
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto, entrada, agora));
        commit["lease_id"] = "lea_1";
        dados["reservation_id"] = "res_2";
        Assert.Null(AutorizacaoOffline.Validar(commit, publica, contexto, entrada, agora));
    }
}
