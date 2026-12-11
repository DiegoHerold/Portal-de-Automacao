"""Catálogo dos contratos Portal-Agent (``contracts/``), sem banco.

Confere que os schemas seguem o draft 2020-12, que toda referência resolve, que cada tipo de
mensagem tem schema e exemplos (válido e inválido), que os exemplos dão o resultado
esperado, que o ``RejectionCode`` do Portal é a lista do contrato e que os vetores do
cadastro do Agent batem com uma implementação de referência escrita aqui.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
from pathlib import Path

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from jsonschema import Draft202012Validator

from modules.dispatch.domain.offer import RejectionCode
from modules.shared.infrastructure.contracts import (
    AGENT_TO_PORTAL,
    CONTRACTS_ROOT,
    PORTAL_TO_AGENT,
    ContractViolation,
    catalog,
    ensure_valid_message,
    validate_document,
    validate_message,
)

CATALOGO = catalog()
EXEMPLOS = CONTRACTS_ROOT / "examples"
SENTIDOS = {"agent-to-portal": AGENT_TO_PORTAL, "portal-to-agent": PORTAL_TO_AGENT}
PASTA_DO_SENTIDO = {sentido: pasta for pasta, sentido in SENTIDOS.items()}


def _ler(caminho: Path):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _arquivos_de_exemplo() -> list[Path]:
    return sorted(p for p in EXEMPLOS.rglob("*.json") if p.name != "example.schema.json")


def _id(caminho: Path) -> str:
    return caminho.relative_to(EXEMPLOS).as_posix()


# ------------------------------------------------------------------------------- schemas


def test_todo_schema_segue_o_draft_2020_12_e_tem_id_do_proprio_caminho() -> None:
    arquivos = sorted(CONTRACTS_ROOT.rglob("*.schema.json"))

    assert arquivos
    for caminho in arquivos:
        relativo = caminho.relative_to(CONTRACTS_ROOT).as_posix()
        schema = _ler(caminho)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema", relativo
        assert schema["$id"].endswith("/contracts/" + relativo), relativo
        assert CATALOGO.ids_by_path[relativo] == schema["$id"]
    for schema in CATALOGO.schemas.values():
        Draft202012Validator.check_schema(schema)


def _refs(no):
    if isinstance(no, dict):
        for chave, valor in no.items():
            if chave == "$ref" and isinstance(valor, str):
                yield valor
            else:
                yield from _refs(valor)
    elif isinstance(no, list):
        for item in no:
            yield from _refs(item)


def test_toda_referencia_resolve() -> None:
    total = 0
    for schema_id, schema in CATALOGO.schemas.items():
        resolver = CATALOGO.registry.resolver(base_uri=schema_id)
        for ref in _refs(schema):
            resolver.lookup(ref)  # levanta Unresolvable se não resolve
            total += 1

    assert total > 100


# ------------------------------------------------------------------- catálogo de mensagens

TIPOS_OBRIGATORIOS = {
    AGENT_TO_PORTAL: {
        "agent.connect", "agent.heartbeat", "agent.profile.updated", "agent.capacity.updated", "agent.capabilities.updated",
        "agent.diagnostic.result", "agent.update.progress", "agent.sync_state", "agent.desired_state.status", "agent.implantacao.relatorio", "agent.dados.andamento", "agent.command.ack",
        "execution.accepted", "execution.rejected", "execution.lease.renew", "execution.started", "execution.event.batch",
        "execution.completed", "execution.failed", "execution.cancelled", "execution.timed_out",
        "artifact.created", "artifact.uploaded", "artifact.failed",
    },
    PORTAL_TO_AGENT: {
        "agent.connected", "portal.ack", "portal.error", "portal.disconnect", "agent.configuration.update",
        "agent.diagnostic.request", "agent.capabilities.request", "agent.update.request", "agent.action.request",
        "agent.desired_state", "execution.offer", "execution.commit", "execution.cancel", "agent.dados.pedido",
    },
}
TIPOS_REMOVIDOS = {
    "agent.resumed", "execution.recovered", "agent.drain.request", "execution.status.request",
    "runtime.prepare", "package.prepare", "cache.cleanup",
}


def test_catalogo_de_mensagens_tem_os_tipos_do_protocolo_e_so_eles() -> None:
    tipos = CATALOGO.message_types
    por_sentido = {sentido: {nome for nome, tipo in tipos.items() if tipo.direction == sentido} for sentido in SENTIDOS.values()}

    assert por_sentido == TIPOS_OBRIGATORIOS
    assert not TIPOS_REMOVIDOS & set(tipos)
    assert tipos["agent.connected"].direction == PORTAL_TO_AGENT


def test_cada_tipo_aponta_para_um_schema_da_pasta_do_seu_sentido() -> None:
    usados = set()
    for nome, tipo in CATALOGO.message_types.items():
        assert tipo.schema.startswith(f"messages/{PASTA_DO_SENTIDO[tipo.direction]}/"), nome
        assert tipo.schema in CATALOGO.ids_by_path, nome
        usados.add(tipo.schema)

    # Todo schema de mensagem é usado por um tipo; a única exceção é a base dos terminais.
    na_pasta = {relativo for relativo in CATALOGO.ids_by_path if relativo.startswith("messages/")}
    assert na_pasta - usados == {"messages/agent-to-portal/execution-terminal.schema.json"}


def test_comando_so_vai_do_portal_para_o_agent_e_tem_validade_padrao() -> None:
    for nome, tipo in CATALOGO.message_types.items():
        if tipo.kind == "comando":
            assert tipo.direction == PORTAL_TO_AGENT, nome
            assert isinstance(tipo.default_validity_seconds, int) and tipo.default_validity_seconds > 0, nome
        else:
            assert tipo.default_validity_seconds is None, nome


def test_payload_nao_repete_a_identidade_do_envelope() -> None:
    for nome, tipo in CATALOGO.message_types.items():
        propriedades = CATALOGO.schemas[CATALOGO.schema_id(tipo.schema)].get("properties", {})
        assert "agent_id" not in propriedades, nome
        assert "agent_instance_id" not in propriedades, nome


# ------------------------------------------------------------------------------- exemplos


def test_cada_tipo_tem_exemplo_valido_e_invalido_no_seu_sentido() -> None:
    faltando = []
    for nome, tipo in CATALOGO.message_types.items():
        pasta = PASTA_DO_SENTIDO[tipo.direction]
        for situacao in ("valid", "invalid"):
            arquivos = [p for p in (EXEMPLOS / situacao / pasta).glob("*.json") if p.stem.split("--")[0] == nome]
            if not arquivos:
                faltando.append(f"{situacao}/{pasta}/{nome}")

    assert faltando == []


def test_exemplos_seguem_o_formato_e_o_nome_do_arquivo() -> None:
    arquivos = _arquivos_de_exemplo()

    assert len(arquivos) >= 2 * len(CATALOGO.message_types)
    for caminho in arquivos:
        exemplo = _ler(caminho)
        situacao, pasta = caminho.parent.parent.name, caminho.parent.name
        assert validate_document("examples/example.schema.json", exemplo) is None, _id(caminho)
        assert situacao in ("valid", "invalid"), _id(caminho)
        assert ("erro_esperado" in exemplo) == (situacao == "invalid"), _id(caminho)
        nome = caminho.stem.split("--")[0]
        if pasta == "documents":
            assert "documento" in exemplo, _id(caminho)
            assert Path(exemplo["schema"]).name == f"{nome}.schema.json", _id(caminho)
            assert exemplo["schema"] in CATALOGO.ids_by_path, _id(caminho)
        else:
            assert pasta in SENTIDOS, _id(caminho)
            assert "mensagem" in exemplo, _id(caminho)
            mensagem = exemplo["mensagem"]
            if isinstance(mensagem, dict) and "message_type" in mensagem:
                assert mensagem["message_type"] == nome, _id(caminho)


def _conferir(caminho: Path, exemplo: dict):
    pasta = caminho.parent.name
    if pasta == "documents":
        return validate_document(exemplo["schema"], exemplo["documento"])
    return validate_message(exemplo["mensagem"], SENTIDOS[pasta])


@pytest.mark.parametrize("caminho", [p for p in _arquivos_de_exemplo() if p.parent.parent.name == "valid"], ids=_id)
def test_exemplo_valido_passa(caminho: Path) -> None:
    assert _conferir(caminho, _ler(caminho)) is None


@pytest.mark.parametrize("caminho", [p for p in _arquivos_de_exemplo() if p.parent.parent.name == "invalid"], ids=_id)
def test_exemplo_invalido_falha_com_o_erro_esperado(caminho: Path) -> None:
    exemplo = _ler(caminho)
    esperado = exemplo["erro_esperado"]

    erro = _conferir(caminho, exemplo)

    assert erro is not None
    assert erro.code == esperado["codigo"], erro
    if "caminho" in esperado:
        assert esperado["caminho"] == erro.path or esperado["caminho"] in erro.paths, erro


# ------------------------------------------------------------------- códigos e limites


def test_rejection_code_do_portal_e_a_lista_do_contrato() -> None:
    contrato = _ler(CONTRACTS_ROOT / "errors" / "rejection-codes.json")
    oferta_recusada = _ler(CONTRACTS_ROOT / "messages" / "agent-to-portal" / "execution-rejected.schema.json")

    assert len(contrato["enum"]) == len(set(contrato["enum"]))
    assert {codigo.value for codigo in RejectionCode} == set(contrato["enum"])
    assert set(contrato["x-descricao"]) == set(contrato["enum"])
    assert RejectionCode.AGENT_UPDATING == "AGENT_UPDATING"
    assert oferta_recusada["properties"]["rejection_code"] == {"$ref": "../../errors/rejection-codes.json"}


def test_codigos_do_portal_error() -> None:
    contrato = _ler(CONTRACTS_ROOT / "errors" / "portal-error-codes.json")
    fechamentos = set(_ler(CONTRACTS_ROOT / "protocol" / "v1" / "close-codes.json")["codigos"])

    assert set(contrato["enum"]) == {
        "AUTHENTICATION_FAILED", "HANDSHAKE_INVALID", "PROTOCOL_NEGOTIATION_FAILED", "ENVELOPE_INVALID", "PAYLOAD_INVALID",
        "MESSAGE_TOO_LARGE", "MESSAGE_TYPE_NOT_SUPPORTED", "RATE_LIMITED", "MESSAGE_ID_CONFLICT", "CLOCK_SKEW",
        "STATE_CONFLICT", "NOT_FOUND", "IDENTITY_MISMATCH", "SESSION_EXPIRED", "GATEWAY_INTERNAL_ERROR",
    }
    assert set(contrato["x-codigos"]) == set(contrato["enum"])
    for codigo, regra in contrato["x-codigos"].items():
        assert isinstance(regra["fatal"], bool) and isinstance(regra["retryable"], bool), codigo
        assert regra.get("descricao"), codigo
        # Erro fatal diz com que código a conexão fecha.
        assert ("fechamento" in regra) == regra["fatal"], codigo
        if regra["fatal"]:
            assert str(regra["fechamento"]) in fechamentos, codigo


def test_codigos_de_fechamento() -> None:
    codigos = _ler(CONTRACTS_ROOT / "protocol" / "v1" / "close-codes.json")["codigos"]

    assert set(codigos) == {"1000", "1003", "1008", "1009", "1011", "4000", "4001", "4003", "4008", "4010"}
    for numero, codigo in codigos.items():
        assert codigo["nome"] and codigo["descricao"], numero
        assert codigo["reconectar"] in {"imediato", "nova_sessao", "depois", "nao"}, numero


def test_limites_sao_fonte_unica_e_batem_com_os_schemas() -> None:
    from modules.telemetry.application.use_cases.events import MAX_BATCH_BYTES, MAX_EVENTS_PER_BATCH

    limites = CATALOGO.limits
    websocket = limites["websocket"]
    lote = CATALOGO.schemas[CATALOGO.schema_id("messages/agent-to-portal/execution-event-batch.schema.json")]
    capacidades = CATALOGO.schemas[CATALOGO.schema_id("messages/agent-to-portal/agent-capabilities-updated.schema.json")]
    conectado = _ler(EXEMPLOS / "valid" / "portal-to-agent" / "agent.connected.json")

    assert validate_document("protocol/v1/limits.schema.json", limites) is None
    assert websocket["max_frame_bytes"] == 1_048_576
    assert websocket["max_message_bytes"] == 65_536
    assert websocket["max_message_bytes_by_type"] == {
        "agent.connect": 16_384,
        "agent.heartbeat": 24_576,
        "agent.sync_state": 262_144,
        "agent.profile.updated": 262_144,  # Fase 3: o inventário da máquina
        "agent.implantacao.relatorio": 262_144,  # Fase 4: etapas e testes de prontidão
        "agent.capabilities.updated": 65_536,
        "execution.event.batch": 1_000_000,
    }
    assert websocket["rate_limit"] == {"messages_per_second": 20, "burst_messages": 40, "bytes_per_second": 2_097_152, "burst_bytes": 4_194_304}
    assert websocket["refusals_before_disconnect"] == {"count": 100, "window_seconds": 60}
    assert limites["https"]["max_json_body_bytes"] == 8_192
    for tipo, limite in websocket["max_message_bytes_by_type"].items():
        assert CATALOGO.message_types[tipo].direction == AGENT_TO_PORTAL, tipo
        assert limite <= websocket["max_frame_bytes"], tipo
    # Igual ao modo direto (automation-events/v1): 500 eventos e 1 000 000 de bytes por lote.
    assert websocket["max_events_per_batch"] == MAX_EVENTS_PER_BATCH == lote["properties"]["events"]["maxItems"]
    assert websocket["max_message_bytes_by_type"]["execution.event.batch"] == MAX_BATCH_BYTES
    assert websocket["max_capabilities_per_message"] == capacidades["properties"]["capabilities"]["maxItems"]
    # O agent.connected leva o bloco websocket inteiro, sem cópia divergente.
    assert conectado["mensagem"]["payload"]["limits"] == websocket


ACOES = {
    # chave: (validade, intervalo mínimo, confirmação, desligada por padrão)
    "verificar_agora": (900, 30, False, False),
    "drenar": (900, 0, False, False),
    "retomar": (900, 0, False, False),
    "reiniciar_nucleo": (300, 600, False, False),
    "limpar_versoes_antigas": (900, 3600, False, False),
    "enviar_diagnostico": (900, 300, False, False),
    "ligar_modo_direto": (900, 0, False, False),
    "voltar_ao_agent": (900, 0, False, False),
    "reiniciar_sessao_robo": (900, 1800, True, True),
}


def test_catalogo_fechado_de_acoes() -> None:
    schema = _ler(CONTRACTS_ROOT / "actions" / "v1" / "actions.schema.json")

    encontradas = {}
    for opcao in schema["oneOf"]:
        chave = opcao["properties"]["action"]["const"]
        assert opcao["title"] == chave
        assert opcao["additionalProperties"] is False, chave
        encontradas[chave] = (opcao["x-validade-s"], opcao["x-intervalo-minimo-s"], opcao["x-confirmacao"], opcao["x-desligada-por-padrao"])

    assert encontradas == ACOES
    assert validate_document("actions/v1/actions.schema.json", {"action": "enviar_diagnostico", "args": {"horas_de_log": 73}}) is not None
    assert validate_document("actions/v1/actions.schema.json", {"action": "cancelar_execucao"}) is not None


# ------------------------------------------------------------------------------ validador


def _heartbeat(**envelope) -> dict:
    mensagem = _ler(EXEMPLOS / "valid" / "agent-to-portal" / "agent.heartbeat.json")["mensagem"]
    mensagem.update(envelope)
    return mensagem


def test_tipo_de_outro_sentido_nao_e_suportado() -> None:
    ack = _ler(EXEMPLOS / "valid" / "portal-to-agent" / "portal.ack.json")["mensagem"]

    assert validate_message(ack, PORTAL_TO_AGENT) is None
    assert validate_message(ack, AGENT_TO_PORTAL).code == "MESSAGE_TYPE_NOT_SUPPORTED"


def test_mensagem_acima_do_limite_do_tipo() -> None:
    heartbeat = _heartbeat()
    capacidades = _ler(EXEMPLOS / "valid" / "agent-to-portal" / "agent.capabilities.updated.json")["mensagem"]
    capacidades["payload"]["capabilities"] = [
        {"key": f"cap.{n}", "status": "available", "observed_at": "2026-11-27T13:00:00Z", "attributes": {"texto": "x" * 400}}
        for n in range(200)
    ]
    lote = _ler(EXEMPLOS / "valid" / "agent-to-portal" / "execution.event.batch.json")["mensagem"]
    lote["payload"]["events"] = [{"event_id": "evt_1", "event_sequence": 1, "event_type": "log", "occurred_at": "2026-11-27T13:00:00Z",
                                  "payload": {"message": "x" * 1_000_000}}]

    assert validate_message(heartbeat, AGENT_TO_PORTAL, size_bytes=24_576) is None
    assert validate_message(heartbeat, AGENT_TO_PORTAL, size_bytes=24_577).code == "MESSAGE_TOO_LARGE"
    assert validate_message(capacidades, AGENT_TO_PORTAL).code == "MESSAGE_TOO_LARGE"
    assert validate_message(lote, AGENT_TO_PORTAL).code == "MESSAGE_TOO_LARGE"


@pytest.mark.parametrize(
    ("sent_at", "valido"),
    [
        ("2026-11-27T13:00:00Z", True),
        ("2026-11-27T13:00:00.123Z", True),
        ("2026-11-27T13:00:00.123456789Z", True),
        ("2026-11-27T10:00:00-03:00", True),
        ("2026-11-27T13:00:00+00:00", True),
        ("2026-11-27T13:00:00", False),
        ("2026-11-27 13:00:00Z", False),
        ("20261127T130000Z", False),
        ("2026-02-30T13:00:00Z", False),
        ("2026-11-27T13:00:00z", False),
    ],
)
def test_data_hora_rfc_3339_com_fuso(sent_at: str, valido: bool) -> None:
    erro = validate_message(_heartbeat(sent_at=sent_at), AGENT_TO_PORTAL)

    assert (erro is None) is valido, erro


def test_padrao_casa_ate_o_fim_como_no_ecma_262() -> None:
    erro = validate_message(_heartbeat(agent_id="agt_abc\n"), AGENT_TO_PORTAL)

    assert erro.code == "ENVELOPE_INVALID"
    assert erro.path == "/agent_id"


def test_ensure_valid_message_levanta_com_o_erro() -> None:
    with pytest.raises(ContractViolation) as falha:
        ensure_valid_message(_heartbeat(message_type="agent.resumed"), AGENT_TO_PORTAL)

    assert falha.value.error.code == "MESSAGE_TYPE_NOT_SUPPORTED"
    ensure_valid_message(_heartbeat(), AGENT_TO_PORTAL)


def test_validate_document_aceita_o_id_ou_o_caminho() -> None:
    caminho = "enrollment/v1/challenge-request.schema.json"
    documento = {"agent_id": "agt_1", "agent_instance_id": "agi_1"}

    assert validate_document(caminho, documento) is None
    assert validate_document(CATALOGO.schema_id(caminho), documento) is None
    assert validate_document(caminho, {"agent_id": "agt_1"}).path == "/agent_instance_id"
    with pytest.raises(KeyError):
        validate_document("enrollment/v1/nao-existe.schema.json", {})


# ----------------------------------------------------------- vetores do cadastro do Agent

VETORES = _ler(CONTRACTS_ROOT / "enrollment" / "v1" / "test-vectors.json")
PREFIXO_CODIGO = b"portal-automacoes/agent-enrollment/1\n"
PREFIXO_MENSAGEM = "portal-automacoes/agent/1"


def _chave(pem: str) -> ec.EllipticCurvePublicKey:
    chave = serialization.load_pem_public_key(pem.encode("ascii"))
    assert isinstance(chave, ec.EllipticCurvePublicKey) and isinstance(chave.curve, ec.SECP256R1)
    return chave


def _der_canonico(pem: str) -> bytes:
    return _chave(pem).public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)


def codigo_de_referencia(pem: str) -> tuple[str, str]:
    """Implementação de referência: SHA-256 de (prefixo + DER canônico da SPKI), base32 RFC 4648,
    10 primeiros símbolos em XXXXX-XXXXX. Devolve (sha256 em hex, código)."""
    resumo = hashlib.sha256(PREFIXO_CODIGO + _der_canonico(pem)).digest()
    simbolos = base64.b32encode(resumo).decode("ascii")[:10]
    return resumo.hex(), f"{simbolos[:5]}-{simbolos[5:]}"


def mensagem_de_referencia(agent_id: str, agent_instance_id: str, challenge_id: str, nonce: str) -> str:
    return f"{PREFIXO_MENSAGEM}|{agent_id}|{agent_instance_id}|{challenge_id}|{nonce}"


def test_vetores_usam_o_prefixo_e_a_formula_do_contrato() -> None:
    assert VETORES["codigo_de_conferencia"]["prefixo"].encode("ascii") == PREFIXO_CODIGO
    assert VETORES["mensagem_assinada"]["formula"].startswith(PREFIXO_MENSAGEM + "|")
    assert len(VETORES["codigo_de_conferencia"]["vetores"]) >= 3
    assert len(VETORES["mensagem_assinada"]["vetores"]) >= 2


@pytest.mark.parametrize("vetor", VETORES["codigo_de_conferencia"]["vetores"], ids=lambda v: v["descricao"])
def test_codigo_de_conferencia_confere(vetor: dict) -> None:
    resumo, codigo = codigo_de_referencia(vetor["public_key_pem"])
    corpo = "".join(linha for linha in vetor["public_key_pem"].splitlines() if linha and not linha.startswith("-----"))

    assert (resumo, codigo) == (vetor["sha256_hex"], vetor["codigo"])
    # Para chaves P-256 o DER do próprio PEM já é o canônico (ponto não comprimido).
    assert base64.b64decode(corpo) == _der_canonico(vetor["public_key_pem"])
    assert validate_document("enrollment/v1/enrollment-request.schema.json", {
        "machine_name": "MAQ194", "hostname": "maq194", "public_key": vetor["public_key_pem"], "agent_version": "0.1.0",
        "has_tpm": True, "installation_id": "6f1c2b9e-4d7a-4c3e-9b1f-2a8d5e7c0b41", "verification_code": vetor["codigo"],
    }) is None


def test_mesma_chave_com_outro_texto_da_o_mesmo_codigo() -> None:
    vetores = VETORES["codigo_de_conferencia"]["vetores"]
    por_der: dict[bytes, set[str]] = {}
    for vetor in vetores:
        por_der.setdefault(_der_canonico(vetor["public_key_pem"]), set()).add(vetor["codigo"])

    assert all(len(codigos) == 1 for codigos in por_der.values())
    assert len(por_der) < len(vetores), "falta um vetor da mesma chave em outro texto (CRLF)"
    assert len({codigo for codigos in por_der.values() for codigo in codigos}) == len(por_der)


@pytest.mark.parametrize("vetor", VETORES["mensagem_assinada"]["vetores"], ids=lambda v: v["descricao"])
def test_mensagem_assinada_confere(vetor: dict) -> None:
    campos = {chave: vetor[chave] for chave in ("agent_id", "agent_instance_id", "challenge_id", "nonce")}

    assert mensagem_de_referencia(**campos) == vetor["mensagem"]
    assert all("|" not in valor for valor in campos.values())
    assert validate_document("enrollment/v1/challenge-request.schema.json",
                             {"agent_id": vetor["agent_id"], "agent_instance_id": vetor["agent_instance_id"]}) is None
    assert validate_document("enrollment/v1/challenge.schema.json",
                             {"challenge_id": vetor["challenge_id"], "nonce": vetor["nonce"], "expires_at": "2026-11-27T13:01:00Z"}) is None


def _assinatura_vale(pem: str, mensagem: str, assinatura_b64: str) -> bool:
    try:
        _chave(pem).verify(base64.b64decode(assinatura_b64, validate=True), mensagem.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, binascii.Error):
        return False


@pytest.mark.parametrize("vetor", VETORES["assinaturas"]["vetores"], ids=lambda v: v["descricao"])
def test_assinatura_dos_vetores(vetor: dict) -> None:
    mensagens = {v["mensagem"] for v in VETORES["mensagem_assinada"]["vetores"]}

    assert vetor["mensagem"] in mensagens
    assert _assinatura_vale(vetor["public_key_pem"], vetor["mensagem"], vetor["assinatura_base64"]) is vetor["valida"]


def test_vetores_de_assinatura_cobrem_os_ataques() -> None:
    vetores = VETORES["assinaturas"]["vetores"]
    p1363 = [v for v in vetores if len(base64.b64decode(v["assinatura_base64"])) == 64]

    assert sum(v["valida"] for v in vetores) >= 2
    assert sum(not v["valida"] for v in vetores) >= 3
    assert p1363 and not any(v["valida"] for v in p1363), "falta a assinatura em P1363 (só DER vale)"
    # A assinatura do modo direto não vale para o Agent: prefixos diferentes.
    assert PREFIXO_MENSAGEM != "portal-automacoes/direto/1"
