using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Biason.Agent.Core.Protocolo;
using P = Biason.Agent.Core.Protocolo.Protocolo;

namespace Biason.Agent.Core.Tests;

/// <summary>O que o Agent tem compilado bate com <c>contracts/</c> (os dois lados nunca divergem).</summary>
public sealed class ProtocoloTests
{
    [Fact]
    public void Limites_sao_os_do_contrato()
    {
        JsonNode limites = Contratos.Ler("protocol", "v1", "limits.json");
        JsonNode websocket = limites["websocket"]!;
        Assert.Equal(P.Versao, limites["protocol_version"]!.GetValue<string>());
        Assert.Equal(P.MaximoDoQuadro, websocket["max_frame_bytes"]!.GetValue<int>());
        Assert.Equal(P.MaximoDaMensagem, websocket["max_message_bytes"]!.GetValue<int>());
        Assert.Equal(P.EsperaDoHandshake.TotalSeconds, websocket["handshake_timeout_seconds"]!.GetValue<int>());
        var porTipo = websocket["max_message_bytes_by_type"]!.AsObject().ToDictionary(p => p.Key, p => p.Value!.GetValue<int>());
        Assert.Equal(porTipo.OrderBy(p => p.Key), P.MaximoPorTipo.OrderBy(p => p.Key));
        Assert.Equal(262_144, P.MaximoDe("agent.profile.updated")); // o inventário (Fase 3)
        Assert.Equal(262_144, P.MaximoDe("agent.implantacao.relatorio")); // o relatório da implantação (Fase 4)
    }

    [Fact]
    public void Comandos_e_controles_sao_os_do_contrato()
    {
        JsonObject tipos = Contratos.Ler("messages", "message-types.json").AsObject();
        var doPortal = tipos.Where(t => !t.Key.StartsWith('_') && t.Value!["direcao"]!.GetValue<string>() == "portal_to_agent").ToList();
        var comandos = doPortal.Where(t => t.Value!["classe"]!.GetValue<string>() == "comando").Select(t => t.Key).Order().ToList();
        var controles = doPortal.Where(t => t.Value!["classe"]!.GetValue<string>() == "controle").Select(t => t.Key).Order().ToList();
        Assert.Equal(comandos, P.Comandos.Order().ToList());
        Assert.Equal(controles, P.Controles.Order().ToList());
    }

    [Fact]
    public void Codigos_de_fechamento_sao_os_do_contrato()
    {
        JsonObject codigos = Contratos.Ler("protocol", "v1", "close-codes.json")["codigos"]!.AsObject();
        var esperados = new Dictionary<int, string>
        {
            [CodigosDeFechamento.Normal] = "normal",
            [CodigosDeFechamento.Binario] = "binario",
            [CodigosDeFechamento.Identidade] = "identidade",
            [CodigosDeFechamento.QuadroGrande] = "quadro_grande",
            [CodigosDeFechamento.Interno] = "interno",
            [CodigosDeFechamento.Substituida] = "substituida",
            [CodigosDeFechamento.RevogadoOuQuarentena] = "revogado_ou_quarentena",
            [CodigosDeFechamento.ProtocoloIncompativel] = "protocolo_incompativel",
            [CodigosDeFechamento.ErrosDemais] = "erros_demais",
            [CodigosDeFechamento.SessaoVencida] = "sessao_vencida",
        };
        Assert.Equal(esperados.Count, codigos.Count);
        foreach ((int codigo, string nome) in esperados)
        {
            Assert.Equal(nome, codigos[codigo.ToString(System.Globalization.CultureInfo.InvariantCulture)]!["nome"]!.GetValue<string>());
        }
    }

    [Fact]
    public void Ids_seguem_os_formatos_do_contrato()
    {
        JsonObject defs = Contratos.Ler("protocol", "v1", "common.schema.json")["$defs"]!.AsObject();
        var messageId = new Regex(defs["message_id"]!["pattern"]!.GetValue<string>());
        var instancia = new Regex(defs["agent_instance_id"]!["pattern"]!.GetValue<string>());
        Assert.Matches(messageId, P.NovoMessageId());
        Assert.Matches(instancia, P.NovaInstancia());
        Assert.NotEqual(P.NovaInstancia(), P.NovaInstancia());
    }

    [Fact]
    public void Envelope_tem_os_campos_obrigatorios_e_nada_alem()
    {
        JsonNode schema = Contratos.Ler("protocol", "v1", "envelope.schema.json");
        var obrigatorios = schema["required"]!.AsArray().Select(c => c!.GetValue<string>()).Order().ToList();
        JsonObject envelope = P.Envelope("agent.heartbeat", new JsonObject(), P.NovoMessageId(), "2026-11-30T12:00:00.000Z", "agt_x", "agi_y");
        Assert.Equal(obrigatorios, envelope.Select(c => c.Key).Order().ToList());
    }
}
