from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from modules.catalog.application.dto import ActorDTO, AutomationDTO
from modules.catalog.application.ports import AuditRecorder, CatalogRepository, OutboxPort, TransactionManager
from modules.catalog.domain.errors import DuplicateAutomationKeyError, CatalogValidationError
from modules.catalog.domain.events import automation_event
from modules.catalog.domain.value_objects import AutomationKey
from modules.governance.domain.audit import AuditEvent


@dataclass
class ListAutomations:
    catalog: CatalogRepository

    def execute(self) -> list[AutomationDTO]:
        return self.catalog.list_automations()


@dataclass
class GetAutomation:
    catalog: CatalogRepository

    def execute(self, automation_id: int) -> AutomationDTO:
        automation = self.catalog.get_automation(automation_id)
        if automation is None:
            raise CatalogValidationError("Automation not found.")
        return automation


@dataclass
class CreateAutomation:
    catalog: CatalogRepository
    audit: AuditRecorder
    outbox: OutboxPort
    transaction: TransactionManager

    def execute(self, payload: dict[str, Any], actor: ActorDTO) -> AutomationDTO:
        key = payload.get("key") or payload.get("slug")
        if not isinstance(key, str):
            raise CatalogValidationError("Automation key or slug is required.")
        AutomationKey(key)
        if self.catalog.get_automation_by_key(key) is not None:
            raise DuplicateAutomationKeyError(f"Automation key already exists: {key}")
        slug = payload.get("slug")
        if isinstance(slug, str) and self.catalog.get_automation_by_slug(slug) is not None:
            raise DuplicateAutomationKeyError(f"Automation slug already exists: {slug}")

        automation = self.catalog.create_automation(
            {
                **payload,
                "key": key,
                "status": payload.get("status") or ("active" if payload.get("is_active", True) else "disabled"),
                "created_by": actor.actor_id,
            }
        )
        self.audit.append(
            AuditEvent(
                id=str(uuid4()),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id or actor.actor_email,
                action="automation.created",
                resource_type="automation",
                resource_id=str(automation.id),
                after={"key": automation.key, "name": automation.name},
            )
        )
        self.outbox.append_catalog_event(
            automation_event("automation.created", str(automation.id), {"key": automation.key, "name": automation.name})
        )
        self.transaction.commit()
        return automation


@dataclass
class UpdateAutomationMetadata:
    catalog: CatalogRepository
    audit: AuditRecorder
    outbox: OutboxPort
    transaction: TransactionManager

    def execute(self, automation_id: int, payload: dict[str, Any], actor: ActorDTO) -> AutomationDTO:
        before = self.catalog.get_automation(automation_id)
        if before is None:
            raise CatalogValidationError("Automation not found.")
        if "key" in payload and payload["key"] and payload["key"] != before.key:
            raise CatalogValidationError("Automation key is immutable.")
        automation = self.catalog.update_automation(automation_id, payload)
        self.audit.append(
            AuditEvent(
                id=str(uuid4()),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id or actor.actor_email,
                action="automation.updated",
                resource_type="automation",
                resource_id=str(automation.id),
                before={"name": before.name, "description": before.description, "status": before.status},
                after={"name": automation.name, "description": automation.description, "status": automation.status},
            )
        )
        self.outbox.append_catalog_event(
            automation_event("automation.updated", str(automation.id), {"key": automation.key, "name": automation.name})
        )
        self.transaction.commit()
        return automation


@dataclass
class RestoreAutomation:
    """Volta uma automação arquivada para o Catálogo (o histórico nunca saiu)."""

    catalog: CatalogRepository
    audit: AuditRecorder
    outbox: OutboxPort
    transaction: TransactionManager

    def execute(self, automation_id: int, actor: ActorDTO) -> AutomationDTO:
        before = self.catalog.get_automation(automation_id)
        if before is None:
            raise CatalogValidationError("Automation not found.")
        automation = self.catalog.restore_automation(automation_id)
        self.audit.append(
            AuditEvent(
                id=str(uuid4()),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id or actor.actor_email,
                action="automation.restored",
                resource_type="automation",
                resource_id=str(automation.id),
                before={"status": before.status},
                after={"status": automation.status},
            )
        )
        self.outbox.append_catalog_event(
            automation_event("automation.restored", str(automation.id), {"key": automation.key})
        )
        self.transaction.commit()
        return automation


@dataclass
class ArchiveAutomation:
    catalog: CatalogRepository
    audit: AuditRecorder
    outbox: OutboxPort
    transaction: TransactionManager

    def execute(self, automation_id: int, actor: ActorDTO) -> AutomationDTO:
        before = self.catalog.get_automation(automation_id)
        if before is None:
            raise CatalogValidationError("Automation not found.")
        automation = self.catalog.archive_automation(automation_id)
        self.audit.append(
            AuditEvent(
                id=str(uuid4()),
                actor_type=actor.actor_type,
                actor_id=actor.actor_id or actor.actor_email,
                action="automation.archived",
                resource_type="automation",
                resource_id=str(automation.id),
                before={"status": before.status},
                after={"status": automation.status},
            )
        )
        self.outbox.append_catalog_event(
            automation_event("automation.archived", str(automation.id), {"key": automation.key})
        )
        self.transaction.commit()
        return automation


class AutomacaoRodando(RuntimeError):
    """Há execução desta automação rodando (ou já entregue a uma máquina): não apaga no meio."""


def _sem_efeito(*_args: Any) -> Any:
    return 0


@dataclass
class ApagarAutomacao:
    """Apagar de vez (10/12/2026, a pedido do usuário). A automação some de todas as telas, inclusive das
    Arquivadas, e não volta: a linha fica, marcada como apagada, só para o histórico das execuções e a
    auditoria. Com execução rodando, não apaga. Os jobs que esperavam na fila são cancelados, os agendamentos
    arquivados, os webhooks desligados e as instâncias diretas revogadas (cada contexto faz a sua parte; aqui
    só se fecha a transação). A chave fica livre: publicar a mesma chave cria uma automação nova."""

    catalog: CatalogRepository
    audit: AuditRecorder
    outbox: OutboxPort
    transaction: TransactionManager
    rodando: Callable[[int], int] = _sem_efeito
    cancelar_esperando: Callable[[int, datetime], int] = _sem_efeito
    desligar_disparos: Callable[[int, datetime], dict[str, int]] = field(
        default=lambda _automation_id, _agora: {"agendamentos": 0, "webhooks": 0})
    revogar_instancias: Callable[[int, str | None, datetime], int] = _sem_efeito
    # Os valores digitados para a automação (o cofre dela) saem junto; os segredos de reuso ficam.
    apagar_valores: Callable[[str], int] = field(default=lambda _chave: 0)
    agora: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))

    def execute(self, automation_id: int, actor: ActorDTO) -> dict[str, Any]:
        before = self.catalog.get_automation(automation_id)
        if before is None:
            raise CatalogValidationError("Automation not found.")
        rodando = int(self.rodando(automation_id) or 0)
        if rodando:
            raise AutomacaoRodando(
                f"{rodando} execução(ões) desta automação rodando agora: espere terminar ou pare antes de apagar.")
        agora = self.agora()
        por = actor.actor_id or actor.actor_email
        canceladas = int(self.cancelar_esperando(automation_id, agora) or 0)
        disparos = self.desligar_disparos(automation_id, agora)
        instancias = int(self.revogar_instancias(automation_id, por, agora) or 0)
        valores = int(self.apagar_valores(before.key) or 0) if before.key else 0  # antes da chave mudar
        self.catalog.apagar_automation(automation_id, agora)
        resumo = {"canceladas_na_fila": canceladas, "agendamentos_arquivados": int(disparos.get("agendamentos", 0)),
                  "webhooks_desligados": int(disparos.get("webhooks", 0)), "instancias_revogadas": instancias,
                  "valores_apagados": valores}
        self.audit.append(
            AuditEvent(
                id=str(uuid4()),
                actor_type=actor.actor_type,
                actor_id=por,
                action="automation.deleted",
                resource_type="automation",
                resource_id=str(before.id),
                before={"key": before.key, "slug": before.slug, "name": before.name, "status": before.status},
                after=resumo,
                occurred_at=agora,
            )
        )
        self.outbox.append_catalog_event(automation_event("automation.deleted", str(before.id), {"key": before.key}))
        self.transaction.commit()
        return {"id": before.id, "nome": before.name, **resumo}
