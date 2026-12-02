"""Pasta local (Fase 5b do Agent, ADR-033): uma automação que está numa pasta de uma máquina, sem assinatura.

Quem gerencia Máquinas aponta a pasta na janela da máquina; o ``automation.yaml`` dela vira uma automação do Portal
marcada "local nesta máquina · sem assinatura" (entrada ``local``: sem pacote, e a Fila recusa pô-la para rodar). O
nome, as etapas, os itens e as entradas vêm do manifesto da pasta, para o formulário e o acompanhamento. Ela só roda
pela janela da máquina dela, na conta de quem está ali; o caminho da pasta fica só na máquina (S1: o Portal não
escolhe o código nem manda rodar).

Apontar a mesma pasta de novo (o mesmo ``id`` do manifesto, na mesma máquina) atualiza: uma versão nova com o
manifesto de agora.
"""

from __future__ import annotations

import copy
import re
from datetime import UTC, datetime
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from modules.catalog.application.dto import ActorDTO
from modules.catalog.application.instalada import chave_de
from modules.catalog.application.use_cases import (
    CreateAutomation,
    CreateAutomationVersion,
    PublishAutomationVersion,
    RestoreAutomation,
)
from modules.catalog.domain.errors import CatalogValidationError
from modules.catalog.domain.manifest import ENTRYPOINT_LOCAL, parse_automation_manifest
from modules.catalog.domain.value_objects import AUTOMATION_KEY_RE

LIMITE_DO_MANIFESTO = 256 * 1024
CATEGORIA = ("pastas-locais", "Pastas locais", "Automações em pastas de uma máquina, sem assinatura (rodam só por lá).")


def _no_manifesto(dados: dict[str, Any], campo: str) -> Any:
    """``id``, ``name``... no topo (formato do schema) ou dentro de ``automation`` (formato antigo)."""
    if isinstance(dados.get("automation"), dict) and campo in dados["automation"]:
        return dados["automation"][campo]
    return dados.get(campo)


def _gravar(dados: dict[str, Any], campo: str, valor: Any) -> None:
    if isinstance(dados.get("automation"), dict):
        dados["automation"][campo] = valor
    else:
        dados[campo] = valor


def ler_manifesto_da_pasta(texto: str) -> dict[str, Any]:
    """O ``automation.yaml`` da pasta, conferido pelas regras do Portal. ``CatalogValidationError`` com o motivo."""
    if not isinstance(texto, str) or not texto.strip() or len(texto.encode("utf-8")) > LIMITE_DO_MANIFESTO:
        raise CatalogValidationError("A pasta precisa de um automation.yaml (até 256 KB).")
    try:
        dados = yaml.safe_load(texto)
    except yaml.YAMLError as exc:
        raise CatalogValidationError(f"O automation.yaml da pasta não é YAML válido: {str(exc)[:200]}") from exc
    if not isinstance(dados, dict):
        raise CatalogValidationError("O automation.yaml da pasta precisa ser um objeto (id, name, version...).")
    manifesto, validacao = parse_automation_manifest(texto)
    if manifesto is None:
        problemas = "; ".join(f"{i.get('path') or ''}: {i.get('message')}".lstrip(": ") for i in (validacao.to_payload() if validacao else [])[:3])
        raise CatalogValidationError(f"O automation.yaml da pasta não passou na conferência{': ' + problemas if problemas else ''}.")
    return dados


class RegistrarPastaLocal:
    def __init__(self, db: Session, catalog: Any, audit: Any, outbox: Any, transaction: Any) -> None:
        self.db = db
        self.partes = (catalog, audit, outbox, transaction)
        self.catalog = catalog

    def _categoria(self) -> int:
        from modules.catalog.infrastructure.orm.models import CatalogCategoryRecord

        existente = self.db.scalar(select(CatalogCategoryRecord.id).where(CatalogCategoryRecord.slug == CATEGORIA[0]))
        if existente is not None:
            return int(existente)
        categoria = CatalogCategoryRecord(slug=CATEGORIA[0], name=CATEGORIA[1], description=CATEGORIA[2], is_active=True)
        self.db.add(categoria)
        self.db.flush()
        return int(categoria.id)

    def _versao_livre(self, automation_id: int, versao: str) -> str:
        if self.catalog.get_version_by_number(automation_id, versao) is None:
            return versao
        base = re.sub(r"-local\.\d+$", "", versao)
        for n in range(1, 10_000):
            candidata = f"{base}-local.{n}"
            if self.catalog.get_version_by_number(automation_id, candidata) is None:
                return candidata
        raise CatalogValidationError("Versões locais demais para esta pasta.")

    def execute(self, *, machine_id: str, nome_da_maquina: str, pasta: str, manifesto: str, user_id: int | None,
                actor: ActorDTO) -> dict[str, Any]:
        from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord

        pasta = str(pasta or "").strip()[:255]
        if not pasta:
            raise CatalogValidationError("Informe o nome da pasta.")
        dados = ler_manifesto_da_pasta(manifesto)
        original = str(_no_manifesto(dados, "id") or "").strip()
        nome = str(_no_manifesto(dados, "name") or original).strip()[:100]
        if not original or not AUTOMATION_KEY_RE.match(original):
            raise CatalogValidationError("O automation.yaml da pasta precisa de um id válido (minúsculas, números, ponto e hífen).")
        chave = f"{original}-local-{chave_de(nome_da_maquina)}"[:120].strip("-.")
        if not AUTOMATION_KEY_RE.match(chave):
            raise CatalogValidationError("Não deu para montar a chave da automação local a partir do id e da máquina.")

        portal = copy.deepcopy(dados)  # o que fica no Portal: a mesma automação, marcada local e sem como rodar
        _gravar(portal, "id", chave)
        _gravar(portal, "name", f"{nome} (local · {nome_da_maquina})"[:180])
        portal["entrypoint"] = {"type": ENTRYPOINT_LOCAL}

        ligacao = self.db.scalar(select(AutomacaoLocalRecord).where(AutomacaoLocalRecord.machine_id == machine_id,
                                                                     AutomacaoLocalRecord.chave_da_pasta == original))
        # A mesma pasta tirada desta máquina e apontada de novo: a automação arquivada volta (o histórico é o mesmo).
        existente = self.catalog.get_automation_by_key(chave) if ligacao is None else None
        if existente is not None and existente.executor_type != "local":
            raise CatalogValidationError(f"Já existe no Portal a automação {chave}, que não é de pasta local.")
        if existente is not None:
            if existente.status == "archived" or not existente.is_active:
                RestoreAutomation(*self.partes).execute(existente.id, actor)
            automation_id = existente.id
        elif ligacao is None:
            automacao = CreateAutomation(*self.partes).execute({
                "key": chave, "slug": chave, "name": str(_no_manifesto(portal, "name")),
                "description": (str(_no_manifesto(dados, "description") or "").strip()[:500] or None),
                "category_id": self._categoria(), "executor_type": "local", "default_priority": "normal",
                "timeout_seconds": 12 * 3600, "max_retries": 0, "is_active": True,
            }, actor)
            automation_id = automacao.id
        else:
            automation_id = ligacao.automation_id
        _gravar(portal, "version", self._versao_livre(automation_id, str(_no_manifesto(dados, "version") or "0.0.1")))
        versao = CreateAutomationVersion(*self.partes).execute(
            automation_id, {"release_notes": f"Pasta local {pasta} em {nome_da_maquina}."},
            yaml.safe_dump(portal, allow_unicode=True, sort_keys=False), actor)
        versao = PublishAutomationVersion(*self.partes).execute(automation_id, versao.id, actor)
        if ligacao is None:
            self.db.add(AutomacaoLocalRecord(automation_id=automation_id, machine_id=machine_id, chave_da_pasta=original,
                                             pasta=pasta, registrada_por=user_id, registrada_em=datetime.now(UTC)))
        else:
            ligacao.pasta = pasta
        self.db.commit()
        return {"automation_id": automation_id, "nome": str(_no_manifesto(portal, "name")), "chave": chave,
                "versao": versao.version, "nova": ligacao is None}


CAMINHO_DO_ARQUIVO = re.compile(r"^(?!(.*/)?\.{1,2}(/|$))(?!.*//)[^/\:*?\"<>|\x00-\x1f\x7f]([^\:*?\"<>|\x00-\x1f\x7f]*[^/\:*?\"<>|\x00-\x1f\x7f])?$")
SHA256 = re.compile(r"^[0-9a-f]{64}$")
LIMITE_DE_ARQUIVOS = 5000


def arquivos_da_pasta(arquivos: Any) -> list[dict[str, Any]]:
    """A lista que a janela leu da pasta (``[{caminho, sha256, tamanho}]``), conferida no formato do contrato."""
    if not isinstance(arquivos, list) or not 1 <= len(arquivos) <= LIMITE_DE_ARQUIVOS:
        raise CatalogValidationError(f"A pasta precisa ter de 1 a {LIMITE_DE_ARQUIVOS} arquivos.")
    lidos: list[dict[str, Any]] = []
    for a in arquivos:
        caminho = a.get("caminho") if isinstance(a, dict) else None
        sha256 = str(a.get("sha256") or "").lower() if isinstance(a, dict) else ""
        tamanho = a.get("tamanho") if isinstance(a, dict) else None
        if (not isinstance(caminho, str) or len(caminho) > 512 or not CAMINHO_DO_ARQUIVO.match(caminho) or not SHA256.match(sha256)
                or not isinstance(tamanho, int) or isinstance(tamanho, bool) or tamanho < 0):
            raise CatalogValidationError("A lista de arquivos da pasta está fora do formato.")
        lidos.append({"caminho": caminho, "sha256": sha256, "tamanho": tamanho})
    if len({a["caminho"] for a in lidos}) != len(lidos):
        raise CatalogValidationError("A lista de arquivos da pasta repete um caminho.")
    if not any(a["caminho"] == "automation.yaml" for a in lidos):
        raise CatalogValidationError("A lista de arquivos da pasta não tem o automation.yaml.")
    return sorted(lidos, key=lambda a: a["caminho"])


class PrepararAssinaturaDaPasta:
    """Fase 5c: "Assinar esta pasta" na janela. Cria a versão ``<versão do yaml>-pasta.N`` da automação local (ainda
    não publicada), monta o manifesto (tipo ``pasta``: cada arquivo da pasta e a entrada do ``automation.yaml``) e abre o
    pedido de assinatura. A janela confere o manifesto com a pasta e assina com a chave de conteúdo deste PC."""

    def __init__(self, db: Session, catalog: Any, audit: Any, outbox: Any, transaction: Any, publicacao: Any) -> None:
        self.db = db
        self.partes = (catalog, audit, outbox, transaction)
        self.catalog = catalog
        self.publicacao = publicacao

    def _versao_livre(self, automation_id: int, base: str) -> str:
        base = re.sub(r"-(local|pasta)\.\d+$", "", base)
        for n in range(1, 10_000):
            candidata = f"{base}-pasta.{n}"
            if self.catalog.get_version_by_number(automation_id, candidata) is None:
                return candidata
        raise CatalogValidationError("Versões assinadas demais para esta pasta.")

    def execute(self, *, automation_id: int, machine_id: str, manifesto: str, arquivos: Any, user_id: int, actor: ActorDTO,
                ip: str | None = None, user_agent: str | None = None) -> dict[str, Any]:
        from modules.catalog.domain import publicacao as dominio
        from modules.catalog.infrastructure.orm.models import AutomacaoLocalRecord, CatalogAutomationRecord
        from modules.shared.infrastructure import confianca

        ligacao = self.db.get(AutomacaoLocalRecord, automation_id)
        automacao = self.db.get(CatalogAutomationRecord, automation_id)
        if ligacao is None or automacao is None or ligacao.machine_id != machine_id:
            raise CatalogValidationError("Esta pasta não é desta máquina.")
        dados = ler_manifesto_da_pasta(manifesto)
        if str(_no_manifesto(dados, "id") or "").strip() != ligacao.chave_da_pasta:
            raise CatalogValidationError("O automation.yaml desta pasta é de outra automação (o id mudou): adicione a pasta de novo.")
        lista = arquivos_da_pasta(arquivos)
        normalizado, _ = parse_automation_manifest(manifesto)
        try:
            entrada = dominio.entrada_da_versao(normalizado.normalized if normalizado else None)
        except dominio.EntradaInvalida as exc:
            raise CatalogValidationError(str(exc)) from exc

        portal = copy.deepcopy(dados)  # a versão no Portal: a mesma automação local, sem como rodar (quem diz é o manifesto)
        _gravar(portal, "id", automacao.key)
        _gravar(portal, "name", automacao.name)
        portal["entrypoint"] = {"type": ENTRYPOINT_LOCAL}
        versao_texto = self._versao_livre(automation_id, str(_no_manifesto(dados, "version") or "0.0.1"))
        _gravar(portal, "version", versao_texto)
        versao = CreateAutomationVersion(*self.partes).execute(
            automation_id, {"release_notes": f"Pasta {ligacao.pasta} assinada na janela da máquina."},
            yaml.safe_dump(portal, allow_unicode=True, sort_keys=False), actor)
        try:
            documento = confianca.montar_manifesto_da_pasta(
                chave=automacao.key, versao=versao_texto, versao_minima="0.0.0", publicado_em=datetime.now(UTC),
                arquivos=lista, entrada=entrada)
        except confianca.PublicacaoRecusada as exc:
            raise CatalogValidationError(f"O manifesto da pasta sai do contrato: {exc.detalhe}") from exc
        previa = self.publicacao.preparar_pasta(versao.id, documento, user_id, ip, user_agent)
        self.db.commit()
        return {**previa, "versao": versao_texto, "automation_id": automation_id, "automacao": automacao.name}
