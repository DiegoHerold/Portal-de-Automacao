from __future__ import annotations

from collections.abc import Callable
from typing import Any

from modules.fleet.application.dto import ActorDTO, AgentDiagnosticDTO
from modules.fleet.application.ports import AgentCommandRepository, AgentDiagnosticRepository, AgentRepository, FleetOutbox, TransactionManager
from modules.fleet.application.use_cases._shared import apply_agent_update, audit, new_id, outbox, utcnow
from modules.fleet.domain.errors import AgentCommandNotFoundError, AgentNotFoundError, MessageValidationError
from modules.governance.application.ports import AuditEventRepository

# Confere um documento contra um schema de contracts/ (caminho relativo); devolve o erro ou None.
# Na API é modules.shared.infrastructure.contracts.validate_document.
ConferirContrato = Callable[[str, Any], Any]

DIAGNOSTIC_REQUEST_SCHEMA = "messages/portal-to-agent/agent-diagnostic-request.schema.json"
UPDATE_REQUEST_SCHEMA = "messages/portal-to-agent/agent-update-request.schema.json"
MAX_DIAGNOSTIC_REASON = 200


class RequestAgentDiagnostic:
    """Pede um diagnóstico. O que entra no diagnóstico é fixo no Agent (regra S3): a API só manda um
    motivo curto, nunca um payload livre."""

    def __init__(self, agents: AgentRepository, commands: AgentCommandRepository, diagnostics: AgentDiagnosticRepository, audit_repo: AuditEventRepository | None, outbox_repo: FleetOutbox | None, transaction: TransactionManager) -> None:
        self.agents = agents
        self.commands = commands
        self.diagnostics = diagnostics
        self.audit = audit_repo
        self.outbox = outbox_repo
        self.transaction = transaction

    def execute(self, agent_id: str, actor: ActorDTO, reason: str | None = None) -> dict[str, Any]:
        _require_agent(self.agents, agent_id)
        payload: dict[str, Any] = {}
        if reason is not None:
            if not isinstance(reason, str) or len(reason) > MAX_DIAGNOSTIC_REASON:
                raise MessageValidationError(f"reason: texto de até {MAX_DIAGNOSTIC_REASON} caracteres.")
            if reason.strip():
                payload["reason"] = reason.strip()
        command = self.commands.create(agent_id, "agent.diagnostic.request", payload)
        diagnostic = self.diagnostics.add(
            AgentDiagnosticDTO(
                id=new_id("adg"),
                agent_id=agent_id,
                agent_instance_id=None,
                request_command_id=command.id,
                status="requested",
                requested_at=utcnow(),
            )
        )
        audit(self.audit, actor, "agent.diagnostic_requested", "agent", agent_id, after={"command_id": command.id, "diagnostic_id": diagnostic.id})
        outbox(self.outbox, "agent.diagnostic_requested", agent_id, {"agent_id": agent_id, "command_id": command.id})
        self.transaction.commit()
        return {"status": "pending_delivery", "command": command, "diagnostic": diagnostic}


class RequestAgentCapabilitiesRefresh:
    def __init__(self, agents: AgentRepository, commands: AgentCommandRepository, audit_repo: AuditEventRepository | None, outbox_repo: FleetOutbox | None, transaction: TransactionManager) -> None:
        self.agents = agents
        self.commands = commands
        self.audit = audit_repo
        self.outbox = outbox_repo
        self.transaction = transaction

    def execute(self, agent_id: str, actor: ActorDTO) -> dict[str, Any]:
        _require_agent(self.agents, agent_id)
        command = self.commands.create(agent_id, "agent.capabilities.request", {})
        audit(self.audit, actor, "agent.capabilities_requested", "agent", agent_id, after={"command_id": command.id})
        outbox(self.outbox, "agent.capabilities.requested", agent_id, {"agent_id": agent_id, "command_id": command.id})
        self.transaction.commit()
        return {"status": "pending_delivery", "command": command}


class RequestAgentUpdate:
    def __init__(self, agents: AgentRepository, commands: AgentCommandRepository, audit_repo: AuditEventRepository | None, outbox_repo: FleetOutbox | None, transaction: TransactionManager,
                 conferir: ConferirContrato | None = None) -> None:
        self.agents = agents
        self.commands = commands
        self.audit = audit_repo
        self.outbox = outbox_repo
        self.transaction = transaction
        self.conferir = conferir

    def execute(self, agent_id: str, actor: ActorDTO, desired_version: str) -> dict[str, Any]:
        agent = _require_agent(self.agents, agent_id)
        payload = {"desired_version": desired_version}
        _conferir(self.conferir, UPDATE_REQUEST_SCHEMA, payload)
        self.agents.save(apply_agent_update(agent, desired_version=desired_version, administrative_status="updating"))
        command = self.commands.create(agent_id, "agent.update.request", payload)
        audit(self.audit, actor, "agent.update_requested", "agent", agent_id, after={"desired_version": desired_version, "command_id": command.id})
        outbox(self.outbox, "agent.update.requested", agent_id, {"agent_id": agent_id, "command_id": command.id})
        self.transaction.commit()
        return {"status": "pending_delivery", "command": command}


class AcknowledgeAgentCommand:
    """``agent.command.ack``: ``received`` guarda; ``completed``, ``rejected`` (com ``reason_code``) e
    ``failed`` encerram. Confirmação repetida não muda nada; comando de outro Agent não existe."""

    def __init__(self, commands: AgentCommandRepository, outbox_repo: FleetOutbox | None, transaction: TransactionManager) -> None:
        self.commands = commands
        self.outbox = outbox_repo
        self.transaction = transaction

    def execute(self, agent_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        command_id = str(payload.get("command_id") or "")
        sequence = payload.get("command_sequence")
        status = str(payload.get("status") or "received")
        acknowledged = self.commands.acknowledge(
            agent_id,
            command_id,
            int(sequence) if sequence is not None else None,
            status,
            utcnow(),
            reason_code=payload.get("reason_code"),
            detail=payload.get("detail"),
        )
        if acknowledged is None:
            raise AgentCommandNotFoundError("Command not found for this Agent.")
        outbox(self.outbox, "agent.command.acknowledged", agent_id, {"agent_id": agent_id, "command_id": command_id, "status": status, "reason_code": payload.get("reason_code")})
        self.transaction.commit()
        return {"command_id": acknowledged.id, "status": acknowledged.status}


class ExpireAgentCommands:
    """Varredor: comando pendente ou enviado que passou da validade vira ``expired`` e não sai mais.
    O gateway também vence os do Agent conectado a cada volta de entrega; este pega os desconectados."""

    def __init__(self, commands: AgentCommandRepository, transaction: TransactionManager) -> None:
        self.commands = commands
        self.transaction = transaction

    def execute(self) -> int:
        vencidos = self.commands.expire_overdue(utcnow())
        self.transaction.commit()
        return vencidos


def _conferir(conferir: ConferirContrato | None, schema: str, documento: Any) -> None:
    if conferir is None:
        return
    erro = conferir(schema, documento)
    if erro is not None:
        caminho = getattr(erro, "path", "") or ""
        raise MessageValidationError(f"{caminho or '(raiz)'}: {getattr(erro, 'message', erro)}")


def _require_agent(agents: AgentRepository, agent_id: str):
    agent = agents.get(agent_id)
    if agent is None:
        raise AgentNotFoundError("Agent not found.")
    return agent
