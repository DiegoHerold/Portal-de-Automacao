"""Implantação pelo Agent (Fase 4, 10/12/2026): o relatório de cada versão em cada máquina.

- ``receber``: ``agent.implantacao.relatorio`` (já conferido pelo contrato) → guarda o último por máquina, chave e
  versão, com ``recebido_em``.
- ``relatorio``: o guardado de uma versão numa máquina, como no contrato (para a distribuição).
- ``da_maquina``: o resumo de cada versão da máquina (chave, versão, situação, etapa atual).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from modules.fleet.domain.errors import AgentNotFoundError, MessageValidationError
from modules.fleet.domain.implantacao import etapa_atual


@dataclass(frozen=True)
class ImplantacaoGuardada:
    machine_id: str
    chave: str
    versao: str
    revisao: int
    situacao: str
    relatorio: dict[str, Any]
    iniciada_em: datetime | None
    atualizada_em: datetime
    recebido_em: datetime


class RepositorioDeImplantacoes(Protocol):
    def maquina_do_agent(self, agent_id: str) -> str | None: ...

    def guardar(self, guardada: ImplantacaoGuardada, agent_id: str) -> bool: ...

    def obter(self, machine_id: str, chave: str, versao: str) -> ImplantacaoGuardada | None: ...

    def da_maquina(self, machine_id: str) -> list[ImplantacaoGuardada]: ...


def _iso(momento: datetime | None) -> str | None:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z") if momento is not None else None


def _momento(valor: Any, campo: str) -> datetime:
    try:
        momento = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError as exc:
        raise MessageValidationError(f"{campo} não é uma data e hora válida.") from exc
    return momento.astimezone(UTC) if momento.tzinfo is not None else momento.replace(tzinfo=UTC)


class ServicoDeImplantacoes:
    def __init__(self, repo: RepositorioDeImplantacoes, agora: Callable[[], datetime] | None = None) -> None:
        self.repo = repo
        self._agora = agora or (lambda: datetime.now(UTC))

    def receber(self, agent_id: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Guarda o relatório; um atrasado não apaga o mais novo. Devolve ``{guardado}``."""
        machine_id = self.repo.maquina_do_agent(agent_id)
        if machine_id is None:
            raise AgentNotFoundError("Este Agent não tem máquina no Portal.")
        guardada = ImplantacaoGuardada(
            machine_id=machine_id, chave=str(payload["key"]), versao=str(payload["version"]),
            revisao=int(payload["revision"]), situacao=str(payload["situacao"]), relatorio=dict(payload),
            iniciada_em=_momento(payload["iniciada_em"], "iniciada_em"),
            atualizada_em=_momento(payload["atualizada_em"], "atualizada_em"), recebido_em=self._agora())
        return {"guardado": self.repo.guardar(guardada, agent_id)}

    def relatorio(self, machine_id: str, chave: str, versao: str) -> dict[str, Any] | None:
        guardada = self.repo.obter(machine_id, chave, versao)
        if guardada is None:
            return None
        relatorio = guardada.relatorio
        return {"situacao": guardada.situacao, "revisao": guardada.revisao, "iniciada_em": _iso(guardada.iniciada_em),
                "atualizada_em": _iso(guardada.atualizada_em), "recebido_em": _iso(guardada.recebido_em),
                "etapas": list(relatorio.get("etapas") or []), "testes": relatorio.get("testes"),
                "configuracao_faltando": list(relatorio.get("configuracao_faltando") or [])}

    def da_maquina(self, machine_id: str) -> list[dict[str, Any]]:
        return [{"chave": g.chave, "versao": g.versao, "situacao": g.situacao,
                 "etapa_atual": etapa_atual(g.relatorio.get("etapas") or []), "atualizada_em": _iso(g.atualizada_em)}
                for g in self.repo.da_maquina(machine_id)]
