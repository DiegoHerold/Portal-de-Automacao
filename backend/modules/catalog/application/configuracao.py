"""Configuração da automação (Fase 4, 10/12/2026): a geral e a de cada máquina, só dos campos que o automation.yaml
declara em ``configuracao`` (os da versão publicada mais nova), nunca segredo.

``ver``: os campos, a geral e cada máquina que tem alguma versão da automação no estado desejado ou valores gravados.
``gravar_geral``, ``gravar_da_maquina`` e ``apagar_da_maquina`` conferem os valores (422 com ``campos``), guardam,
registram ``automacao.configuracao.alterada`` com as chaves que mudaram (nunca os valores) e devolvem as máquinas cujo
estado desejado precisa de revisão nova. Quem chama faz o commit e, depois dele, atualiza o estado desejado.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from modules.catalog.domain.configuracao import ConfiguracaoInvalida, campos_do_manifesto, chaves_alteradas, conferir_valores
from modules.governance.domain.audit import AuditEvent

ACAO_NA_AUDITORIA = "automacao.configuracao.alterada"


class ConfiguracaoRecusada(Exception):
    def __init__(self, mensagem: str, status: int = 422, codigo: str = "VALIDATION_ERROR",
                 detalhes: dict[str, Any] | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status
        self.codigo = codigo
        self.detalhes = detalhes or {}


def _iso(momento: datetime | None) -> str | None:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z") if momento is not None else None


class ServicoDeConfiguracao:
    def __init__(self, repo: Any, maquinas: Any, *, auditoria: Any = None,
                 agora: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.repo = repo
        self.maquinas = maquinas
        self.auditoria = auditoria
        self._agora = agora

    # -- ver --------------------------------------------------------------------------------------
    def _campos(self, automation_id: int) -> tuple[Any, list[Any]]:
        versao = self.repo.versao_mais_nova(automation_id)
        return versao, campos_do_manifesto(versao[2]) if versao else []

    def ver(self, automation_id: int) -> dict[str, Any]:
        if not self.repo.automacao_existe(automation_id):
            raise ConfiguracaoRecusada("Automação não encontrada.", 404, "NOT_FOUND")
        versao, campos = self._campos(automation_id)
        geral = self.repo.geral(automation_id)
        gravadas = self.repo.das_maquinas(automation_id)
        nomes = {**self.maquinas.nomes(gravadas), **self.maquinas.da_automacao(automation_id)}
        maquinas = []
        for machine_id, nome in sorted(nomes.items(), key=lambda par: (par[1].lower(), par[0])):
            registro = gravadas.get(machine_id)
            maquinas.append({"maquina_id": machine_id, "nome": nome,
                             "valores": dict(registro.valores or {}) if registro else {},
                             "atualizado_em": _iso(registro.atualizado_em) if registro else None,
                             "atualizado_por": self.repo.nome_da_pessoa(registro.atualizado_por) if registro else None})
        return {
            "versao": {"id": versao[0], "versao": versao[1]} if versao else None,
            "campos": [c.publico() for c in campos],
            "geral": {"valores": dict(geral.valores or {}) if geral else {},
                      "atualizado_em": _iso(geral.atualizado_em) if geral else None,
                      "atualizado_por": self.repo.nome_da_pessoa(geral.atualizado_por) if geral else None},
            "maquinas": maquinas,
        }

    # -- gravar -----------------------------------------------------------------------------------
    def _conferir(self, automation_id: int, corpo: Any) -> dict[str, Any]:
        if not self.repo.automacao_existe(automation_id):
            raise ConfiguracaoRecusada("Automação não encontrada.", 404, "NOT_FOUND")
        if not isinstance(corpo, Mapping) or "valores" not in corpo:
            raise ConfiguracaoRecusada("Envie os valores da configuração.", 422, "VALIDATION_ERROR",
                                       {"campos": {"valores": "envie um objeto"}})
        _, campos = self._campos(automation_id)
        try:
            return conferir_valores(campos, corpo["valores"])
        except ConfiguracaoInvalida as exc:
            raise ConfiguracaoRecusada("Confira os campos da configuração.", 422, "VALIDATION_ERROR",
                                       {"campos": exc.campos}) from exc

    def _maquina(self, machine_id: str) -> None:
        if not self.maquinas.nomes([machine_id]):
            raise ConfiguracaoRecusada("Máquina não encontrada.", 404, "NOT_FOUND")

    def gravar_geral(self, automation_id: int, corpo: Any, user_id: int | None) -> set[str]:
        valores = self._conferir(automation_id, corpo)
        atual = self.repo.geral(automation_id)
        chaves = chaves_alteradas(atual.valores if atual else {}, valores)
        if not chaves:
            return set()
        self.repo.gravar_geral(automation_id, valores, user_id, self._agora())
        self._auditar(automation_id, user_id, {"escopo": "geral", "chaves": chaves})
        return set(self.maquinas.da_automacao(automation_id))

    def gravar_da_maquina(self, automation_id: int, machine_id: str, corpo: Any, user_id: int | None) -> set[str]:
        valores = self._conferir(automation_id, corpo)
        self._maquina(machine_id)
        atual = self.repo.da_maquina(automation_id, machine_id)
        chaves = chaves_alteradas(atual.valores if atual else {}, valores)
        if not chaves:
            return set()
        self.repo.gravar_da_maquina(automation_id, machine_id, valores, user_id, self._agora())
        self._auditar(automation_id, user_id, {"escopo": "maquina", "maquina_id": machine_id, "chaves": chaves})
        return {machine_id} & set(self.maquinas.da_automacao(automation_id))

    def apagar_da_maquina(self, automation_id: int, machine_id: str, user_id: int | None) -> set[str]:
        if not self.repo.automacao_existe(automation_id):
            raise ConfiguracaoRecusada("Automação não encontrada.", 404, "NOT_FOUND")
        self._maquina(machine_id)
        atual = self.repo.da_maquina(automation_id, machine_id)
        if atual is None:
            return set()
        chaves = chaves_alteradas(atual.valores, {})
        self.repo.apagar_da_maquina(automation_id, machine_id)
        self._auditar(automation_id, user_id, {"escopo": "maquina", "maquina_id": machine_id, "chaves": chaves,
                                               "removida": True})
        return {machine_id} & set(self.maquinas.da_automacao(automation_id))

    def _auditar(self, automation_id: int, user_id: int | None, depois: dict[str, Any]) -> None:
        """Só as chaves que mudaram: o valor de uma configuração não vai para a auditoria."""
        if self.auditoria is None:
            return
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user",
                                         actor_id=str(user_id) if user_id is not None else None,
                                         action=ACAO_NA_AUDITORIA, resource_type="automation",
                                         resource_id=str(automation_id), after=depois, occurred_at=self._agora()))
