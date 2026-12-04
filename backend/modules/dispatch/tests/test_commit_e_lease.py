"""Commit da oferta (um só, no Dispatch) e renovação do lease, com repositórios em memória."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from modules.dispatch.application.dto import ExecutionLeaseDTO, LeaseRenewalCommand, ResourceLockDTO, ResourceReservationDTO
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

    def list_for_attempt(self, attempt_id: str):
        return [item for item in self.itens.values() if item.execution_attempt_id == attempt_id]

    def convert_for_offer(self, offer_id: str, now: datetime) -> None:
        for item in tuple(self.itens.values()):
            if item.execution_offer_id == offer_id:
                self.save(replace(item, status="active", activated_at=now))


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


@pytest.mark.parametrize("reserva_suficiente", [True, False])
def test_commit_offline_so_sela_com_reserva_e_trava_suficientes(reserva_suficiente: bool) -> None:
    from functools import partial

    from cryptography.hazmat.primitives.asymmetric import ec

    from modules.dispatch.infrastructure.assinatura_offline import selar_commit_offline

    offers, attempts, tasks, leases, reservas, travas, commands = _cenario("queued")
    offers.save(replace(offers.get("off_1"), requirements_snapshot={
        "commit_mode": "offline_precommit_v1",
        "offline_authorization": {"agent_id": AGENT, "machine_id": "mch_1", "automation_key": "teste-agent-ok"},
    }))
    agora = datetime.now(UTC)
    fim = agora + timedelta(minutes=20)
    reservas.add(ResourceReservationDTO("res_1", "tsk_1", "att_1", AGENT, INSTANCIA, "background", 1, "reserved", agora,
                                       fim if reserva_suficiente else agora + timedelta(minutes=5), execution_offer_id="off_1"))
    travas.add(ResourceLockDTO("lock_1", "item", "item", "global", AGENT, "att_1", "active", agora, fim))
    caso = CommitExecutionOffer(
        attempts, tasks, offers, leases, commands, _Outbox(), _Transaction(), reservations=reservas, locks=travas,
        selar_offline=partial(selar_commit_offline, chave_de_despacho=ec.generate_private_key(ec.SECP256R1())),
    )
    pedido = dict(offer_id="off_1", attempt_id="att_1", agent_id=AGENT, agent_instance_id=INSTANCIA)
    if not reserva_suficiente:
        with pytest.raises(TaskNotDispatchable):
            caso.execute(**pedido)
        assert not commands.criados and not leases.itens and reservas.get("res_1").status == "reserved"
        return
    resultado = caso.execute(**pedido)
    assert (resultado["lease"].expires_at - resultado["lease"].issued_at).total_seconds() == 1080
    assert reservas.get("res_1").status == "active"
    _, commit = commands.criados[0]
    dados = commit["offline_authorization"]["authorization"]
    assert dados["reservation_id"] == "res_1" and dados["resource_keys"] == ["item"]
    assert dados["execution_attempt_id"] == "att_1"
    assert caso.execute(**pedido)["idempotent"] and len(commands.criados) == 1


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
