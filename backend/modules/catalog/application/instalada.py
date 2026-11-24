"""Automação instalada numa máquina (modo direto, ADR-018), criada só pelo Portal.

Sem manifesto escrito à mão nem script de registro: o Portal monta o manifesto mínimo (nome,
como executa e tempo máximo), cria a automação e publica a versão. O que ela pede para
executar, o que é um item, as etapas e a tabela de itens ela informa ao se conectar
(``declaracao.py``).
"""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from modules.catalog.application.dto import ActorDTO
from modules.catalog.application.use_cases import CreateAutomation, CreateAutomationVersion, PublishAutomationVersion
from modules.catalog.domain.errors import CatalogValidationError
from modules.catalog.domain.manifest import ENTRYPOINT_EXTERNA
from modules.catalog.domain.value_objects import AUTOMATION_KEY_RE

MODOS = {"tela": "Usa a tela da máquina (ocupa a máquina sozinha)",
         "navegador": "Usa um navegador",
         "segundo_plano": "Roda em segundo plano"}
VERSAO_INICIAL = "1.0.0"
HORAS_PADRAO = 12
HORAS_MAXIMAS = 72


def chave_de(nome: str) -> str:
    """``Integração Contábil · Folha`` -> ``integracao-contabil-folha`` (minúsculas, sem acento)."""
    sem_acento = unicodedata.normalize("NFKD", nome).encode("ascii", "ignore").decode("ascii").lower()
    chave = re.sub(r"[^a-z0-9]+", "-", sem_acento).strip("-")[:60].strip("-")
    if chave and not chave[0].isalpha():
        chave = f"a-{chave}"
    return chave if AUTOMATION_KEY_RE.match(chave) else "automacao"


def manifesto(chave: str, nome: str, descricao: str | None, modo: str, tempo_maximo_s: int) -> str:
    return json.dumps({
        "schema_version": "1.0",
        "automation": {"id": chave, "name": nome, "version": VERSAO_INICIAL, "description": descricao or None},
        "runtime": {"id": "externa", "version": "1"},
        "entrypoint": {"type": ENTRYPOINT_EXTERNA},
        "execution": {"mode": modo, "timeout_seconds": tempo_maximo_s},
    }, ensure_ascii=False, indent=2)


def conferir(dados: dict[str, Any]) -> dict[str, Any]:
    """Os campos da tela, conferidos. ``CatalogValidationError`` com a mensagem para a pessoa."""
    nome = str(dados.get("nome") or "").strip()
    if not 3 <= len(nome) <= 120:
        raise CatalogValidationError("Informe o nome da automação (3 a 120 caracteres).")
    categoria = dados.get("categoria_id")
    if not isinstance(categoria, int) or isinstance(categoria, bool) or categoria <= 0:
        raise CatalogValidationError("Escolha a categoria.")
    modo = dados.get("modo") or "tela"
    if modo not in MODOS:
        raise CatalogValidationError("Escolha como ela executa: tela, navegador ou segundo plano.")
    horas = dados.get("tempo_maximo_horas", HORAS_PADRAO)
    if not isinstance(horas, int) or isinstance(horas, bool) or not 1 <= horas <= HORAS_MAXIMAS:
        raise CatalogValidationError(f"Tempo máximo: de 1 a {HORAS_MAXIMAS} horas.")
    descricao = str(dados.get("descricao") or "").strip()[:500] or None
    return {"nome": nome, "categoria_id": categoria, "modo": modo, "tempo_maximo_s": horas * 3600, "descricao": descricao}


class CriarAutomacaoInstalada:
    def __init__(self, catalog: Any, audit: Any, outbox: Any, transaction: Any) -> None:
        self.catalog, self.audit, self.outbox, self.transaction = catalog, audit, outbox, transaction

    def _chave_livre(self, nome: str) -> str:
        base = chave_de(nome)
        for n in range(1, 100):
            chave = base if n == 1 else f"{base}-{n}"
            if self.catalog.get_automation_by_key(chave) is None and self.catalog.get_automation_by_slug(chave) is None:
                return chave
        raise CatalogValidationError("Já existem muitas automações com esse nome; escolha outro.")

    def execute(self, dados: dict[str, Any], actor: ActorDTO) -> tuple[Any, Any]:
        """Devolve ``(automação, versão publicada)``."""
        d = conferir(dados)
        chave = self._chave_livre(d["nome"])
        partes = (self.catalog, self.audit, self.outbox, self.transaction)
        automacao = CreateAutomation(*partes).execute({
            "key": chave, "slug": chave, "name": d["nome"], "description": d["descricao"],
            "category_id": d["categoria_id"], "executor_type": "direto", "default_priority": "normal",
            "timeout_seconds": d["tempo_maximo_s"], "max_retries": 0, "is_active": True,
        }, actor)
        versao = CreateAutomationVersion(*partes).execute(
            automacao.id, {"release_notes": "Criada pelo Portal: instalada numa máquina."},
            manifesto(chave, d["nome"], d["descricao"], d["modo"], d["tempo_maximo_s"]), actor)
        versao = PublishAutomationVersion(*partes).execute(automacao.id, versao.id, actor)
        return automacao, versao
