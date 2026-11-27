"""O que o Agent busca por HTTPS para a tentativa: a entrada do job e o pacote (``contracts/enrollment/v1``).

A tentativa tem de ser do modo agente, daquele Agent e daquela instância (a sessão diz quem é) e estar no
estado certo: a entrada só depois do commit (committed, preparing, running); o pacote desde a oferta
(o Agent pode preparar antes do commit). A recusa diz só o tipo (``outra`` → 403, ``estado`` → 409); o
motivo vai para a auditoria, por quem chama.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from modules.dispatch.domain.entrega import entrada_do_job, entrada_para_o_agent

ESTADOS_DA_ENTRADA = frozenset({"committed", "preparing", "running"})
ESTADOS_DO_PACOTE = frozenset({"offered", "accepted", "committed", "preparing", "running"})

OUTRA = "outra"      # inexistente, de outro Agent, de outra instância ou do modo direto
ESTADO = "estado"    # fora do estado que a rota aceita (ou sem pacote)


class TentativaRecusada(Exception):
    def __init__(self, tipo: str, motivo: str) -> None:
        super().__init__(motivo)
        self.tipo = tipo
        self.motivo = motivo


@dataclass(frozen=True)
class TentativaDoAgent:
    id: str
    task_execution_id: str
    status: str
    executor_type: str
    agent_id: str | None
    agent_instance_id: str | None
    package_id: str | None


@dataclass(frozen=True)
class PacoteDaTentativa:
    package_id: str
    bucket: str
    object_key: str
    sha256: str | None
    size_bytes: int | None


class LeitorDaTentativa(Protocol):
    def tentativa(self, attempt_id: str) -> TentativaDoAgent | None: ...
    def entrada(self, task_execution_id: str) -> tuple[dict[str, Any], dict[str, Any], list[tuple[str, str | None]]]: ...
    def pacote(self, package_id: str) -> PacoteDaTentativa | None: ...


def conferir_tentativa(tentativa: TentativaDoAgent | None, *, agent_id: str, agent_instance_id: str,
                       estados: frozenset[str]) -> TentativaDoAgent:
    if tentativa is None:
        raise TentativaRecusada(OUTRA, "tentativa inexistente")
    if tentativa.executor_type != "agent" or tentativa.agent_id != agent_id:
        raise TentativaRecusada(OUTRA, "tentativa de outro executor")
    if tentativa.agent_instance_id != agent_instance_id:
        raise TentativaRecusada(OUTRA, "tentativa de outra instância do Agent")
    if tentativa.status not in estados:
        raise TentativaRecusada(ESTADO, f"tentativa em {tentativa.status}")
    return tentativa


class EntradaDaTentativa:
    """Parâmetros e itens do job, pela mesma função do modo direto, no formato do contrato do Agent."""

    def __init__(self, leitor: LeitorDaTentativa) -> None:
        self.leitor = leitor

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str) -> dict[str, Any]:
        tentativa = conferir_tentativa(self.leitor.tentativa(attempt_id), agent_id=agent_id,
                                       agent_instance_id=agent_instance_id, estados=ESTADOS_DA_ENTRADA)
        parametros, entrada, registrados = self.leitor.entrada(tentativa.task_execution_id)
        return entrada_para_o_agent(entrada_do_job(parametros, entrada, registrados))


class PacoteDaTentativaDoAgent:
    """Onde está o pacote publicado da versão da tentativa (o Agent confere tamanho e SHA-256)."""

    def __init__(self, leitor: LeitorDaTentativa) -> None:
        self.leitor = leitor

    def execute(self, *, attempt_id: str, agent_id: str, agent_instance_id: str) -> PacoteDaTentativa:
        tentativa = conferir_tentativa(self.leitor.tentativa(attempt_id), agent_id=agent_id,
                                       agent_instance_id=agent_instance_id, estados=ESTADOS_DO_PACOTE)
        pacote = self.leitor.pacote(tentativa.package_id) if tentativa.package_id else None
        if pacote is None:
            raise TentativaRecusada(ESTADO, "tentativa sem pacote disponível")
        return pacote
