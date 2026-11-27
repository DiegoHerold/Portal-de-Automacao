"""Commit da oferta (um só, no Dispatch) e renovação do lease, com repositórios em memória."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from modules.dispatch.application.dto import ExecutionLeaseDTO, LeaseRenewalCommand
from modules.dispatch.application.use_cases.offers import CommitExecutionOffer, RenewExecutionLease
from modules.dispatch.domain.errors import ExecutionAttemptNotFound, ExecutionLeaseNotFound, TaskNotDispatchable
from modules.orchestration.application.dto import ExecutionAttemptDTO, ExecutionOfferDTO, TaskExecutionDTO

AGENT, INSTANCIA = "agt_1", "agi_1"


class _Repo:
    def __init__(self, *itens: Any) -> None:
        self.itens = {item.id: item for item in itens}
        self.liberados: list[str] = []

    def get(self, item_id: str):
        return self.itens.get(item_id)

    def save(self, item, commit_token_hash: str | None = None):
        self.itens[item.id] = item
        return item

    def add(self, item):
        return self.save(item)

    def active_for_attempt(self, attempt_id: str):
        return next((l for l in self.itens.values() if l.execution_attempt_id == attempt_id and l.status in ("active", "suspect")), None)

    def release_for_offer(self, offer_id: str, now: datetime) -> None:
        self.liberados.append(offer_id)

    def release_for_attempt(self, attempt_id: str, now: datetime, reason: str) -> None:
        self.liberados.append(attempt_id)


class _Commands:
    def __init__(self) -> None:
        self.criados: list[tuple[str, dict[str, Any]]] = []

    def create(self, agent_id, message_type, payload, expires_at=None, agent_instance_id=None):
        self.criados.append((message_type, payload))
        return type("Cmd", (), {"id": f"cmd_{len(self.criados)}"})()


class _Outbox:
    def append_event(self, *args: Any) -> None:
        pass


class _Transaction:
    def commit(self) -> None:
        pass

    def rollback(self) -> None:
        pass


def _cenario(task_status: str):
    agora = datetime.now(UTC)
    offer = ExecutionOfferDTO(id="off_1", execution_attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA,
                              status="accepted", requirements_snapshot={"timeout_policy": {}}, offered_at=agora,
                              expires_at=agora + timedelta(seconds=60), accepted_at=agora)
    attempt = ExecutionAttemptDTO(id="att_1", task_execution_id="tsk_1", attempt_number=1, agent_id=AGENT,
                                  agent_instance_id=INSTANCIA, status="accepted", runtime_version_id=None, package_id="pkg_1",
                                  offer_id="off_1", created_at=agora, executor_type="agent", executor_id=AGENT,
                                  machine_id="mch_1")
    task = TaskExecutionDTO(id="tsk_1", execution_id="exe_1", automation_version_id=1, status=task_status, priority=0,
                            parameters={}, input={}, result=None, retry_policy={}, timeout_policy={}, created_at=agora)
    return _Repo(offer), _Repo(attempt), _Repo(task), _Repo(), _Repo(), _Repo(), _Commands()


def test_commit_da_lease_de_600_s_com_60_s_de_graca_e_mantem_a_maquina() -> None:
    offers, attempts, tasks, leases, reservas, travas, commands = _cenario("queued")
    antes = datetime.now(UTC)
    resultado = CommitExecutionOffer(attempts, tasks, offers, leases, commands, _Outbox(), _Transaction(),
                                     reservations=reservas, locks=travas).execute(
        offer_id="off_1", attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA)
    lease = resultado["lease"]
    assert 599 <= (lease.expires_at - antes).total_seconds() <= 601
    assert (lease.grace_until - lease.expires_at).total_seconds() == 60
    tentativa = attempts.get("att_1")
    assert tentativa.status == "committed" and tentativa.machine_id == "mch_1" and tentativa.executor_id == AGENT
    assert commands.criados[-1][0] == "execution.commit"
    # Repetir o commit não cria outro lease nem outro comando.
    de_novo = CommitExecutionOffer(attempts, tasks, offers, leases, commands, _Outbox(), _Transaction()).execute(
        offer_id="off_1", attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA)
    assert de_novo["idempotent"] is True and len(commands.criados) == 1


@pytest.mark.parametrize("status", ["cancelling", "cancelled", "succeeded", "failed", "lost"])
def test_commit_recusa_job_encerrado_ou_cancelando(status: str) -> None:
    offers, attempts, tasks, leases, reservas, travas, commands = _cenario(status)
    with pytest.raises(TaskNotDispatchable):
        CommitExecutionOffer(attempts, tasks, offers, leases, commands, _Outbox(), _Transaction(),
                             reservations=reservas, locks=travas).execute(
            offer_id="off_1", attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA)
    assert commands.criados == [] and leases.itens == {}
    assert offers.get("off_1").status == "cancelled" and attempts.get("att_1").status == "cancelled"
    assert reservas.liberados == ["off_1"] and travas.liberados == ["att_1"]


def _lease(status: str, *, vence_em: timedelta, graca: timedelta) -> ExecutionLeaseDTO:
    agora = datetime.now(UTC)
    return ExecutionLeaseDTO(id="lea_1", execution_attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA,
                             status=status, issued_at=agora + vence_em - timedelta(seconds=600), expires_at=agora + vence_em,
                             last_renewed_at=None, renewal_sequence=1, grace_until=agora + vence_em + graca)


def _renovar(leases: _Repo, attempts: _Repo, *, agent: str = AGENT, lease_id: str = "lea_1", sequencia: int = 2):
    return RenewExecutionLease(attempts, leases, _Outbox(), _Transaction()).execute(LeaseRenewalCommand(
        execution_attempt_id="att_1", lease_id=lease_id, renewal_sequence=sequencia, running=True, observed_at=None,
        agent_id=agent, agent_instance_id=INSTANCIA))


def test_lease_suspeito_volta_dentro_da_graca_e_nao_volta_depois() -> None:
    _, attempts, _, _, _, _, _ = _cenario("running")
    attempts.save(replace(attempts.get("att_1"), status="running"))
    leases = _Repo(_lease("suspect", vence_em=timedelta(seconds=-10), graca=timedelta(seconds=60)))
    renovado = _renovar(leases, attempts)
    assert renovado.status == "active" and renovado.renewal_sequence == 2
    assert (renovado.expires_at - datetime.now(UTC)).total_seconds() > 590

    vencido = _Repo(_lease("suspect", vence_em=timedelta(seconds=-120), graca=timedelta(seconds=60)))
    assert _renovar(vencido, attempts).status == "suspect"
    for status in ("expired", "revoked", "completed"):
        assert _renovar(_Repo(_lease(status, vence_em=timedelta(seconds=300), graca=timedelta(seconds=60))), attempts).status == status


def test_lease_de_outro_agent_ou_inexistente_e_nao_encontrado() -> None:
    _, attempts, _, _, _, _, _ = _cenario("running")
    leases = _Repo(_lease("active", vence_em=timedelta(seconds=300), graca=timedelta(seconds=60)))
    with pytest.raises(ExecutionAttemptNotFound):
        _renovar(leases, attempts, agent="agt_outro")
    with pytest.raises(ExecutionLeaseNotFound):
        _renovar(leases, attempts, lease_id="lea_outro")
