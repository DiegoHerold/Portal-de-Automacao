"""Publicação assinada (27/11/2026): pedidos de assinatura, envelopes, declarações de chaves e pedidos de
declaração. Regras em ``modules/catalog/application/publicacao.py``."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from modules.access.infrastructure.orm.models import AccessUserRecord
from modules.catalog.application.publicacao import Pacote, VersaoParaAssinar
from modules.catalog.domain.manifest import ENTRYPOINT_EXTERNA
from modules.catalog.domain.publicacao import chave_da_automacao
from modules.catalog.infrastructure.orm.models import (
    AutomationPackageRecord,
    CatalogAutomationRecord,
    CatalogAutomationVersionRecord,
    DeclaracaoDeChavesRecord,
    PedidoDeAssinaturaRecord,
    PedidoDeDeclaracaoRecord,
    PublicacaoRecord,
)
from modules.shared.infrastructure.confianca import ALG
from modules.storage.infrastructure.orm.models import StoredObjectRecord


def _iso(momento: datetime | None) -> str | None:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z") if momento else None


class SqlAlchemyPublicacao:
    def __init__(self, db: Session) -> None:
        self.db = db

    def salvar(self) -> None:
        self.db.flush()

    # -- versões e pacotes ---------------------------------------------------------------------------
    def _pacote(self, package_id: str | None) -> Pacote | None:
        linha = self.db.get(AutomationPackageRecord, package_id) if package_id else None
        if linha is None:
            return None
        objeto = self.db.get(StoredObjectRecord, linha.stored_object_id)
        vivo = objeto is not None and objeto.deleted_at is None
        return Pacote(id=linha.id, status=linha.status, sha256=linha.sha256, tamanho=linha.size_bytes,
                      bucket=objeto.bucket if vivo else None, object_key=objeto.object_key if vivo else None)

    def pacote(self, package_id: str) -> Pacote | None:
        return self._pacote(package_id)

    def _versao(self, linha: CatalogAutomationVersionRecord, automacao: CatalogAutomationRecord) -> VersaoParaAssinar:
        entrada = (linha.manifest or {}).get("entrypoint") if isinstance(linha.manifest, dict) else None
        externa = linha.entrypoint_type == ENTRYPOINT_EXTERNA or (isinstance(entrada, dict) and entrada.get("type") == ENTRYPOINT_EXTERNA)
        return VersaoParaAssinar(id=linha.id, automation_id=automacao.id, automation_key=chave_da_automacao(automacao.key, linha.manifest if isinstance(linha.manifest, dict) else None, automacao.slug),
                                 automation_nome=automacao.name, versao=linha.version, status=linha.status, externa=externa,
                                 commit=linha.source_commit_sha, exigida=bool(linha.assinatura_exigida),
                                 pacote=self._pacote(linha.package_id),
                                 manifesto=linha.manifest if isinstance(linha.manifest, dict) else None)

    def versao(self, version_id: int) -> VersaoParaAssinar | None:
        linha = self.db.get(CatalogAutomationVersionRecord, version_id)
        automacao = self.db.get(CatalogAutomationRecord, linha.automation_id) if linha is not None else None
        return self._versao(linha, automacao) if linha is not None and automacao is not None else None

    def versoes_da_automacao(self, automation_id: int) -> list[VersaoParaAssinar]:
        automacao = self.db.get(CatalogAutomationRecord, automation_id)
        if automacao is None:
            return []
        linhas = self.db.scalars(select(CatalogAutomationVersionRecord)
                                 .where(CatalogAutomationVersionRecord.automation_id == automation_id)).all()
        return [self._versao(linha, automacao) for linha in linhas]

    # -- envelopes -----------------------------------------------------------------------------------
    def publicacao_da_versao(self, version_id: int) -> PublicacaoRecord | None:
        return self.db.scalar(select(PublicacaoRecord).where(PublicacaoRecord.automation_version_id == version_id))

    def publicacao_do_pacote(self, package_id: str) -> PublicacaoRecord | None:
        return self.db.scalar(select(PublicacaoRecord).where(PublicacaoRecord.package_id == package_id)
                              .order_by(PublicacaoRecord.assinada_em.desc()).limit(1))

    def publicacoes_da_automacao(self, automation_id: int) -> dict[int, PublicacaoRecord]:
        linhas = self.db.scalars(select(PublicacaoRecord).join(
            CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == PublicacaoRecord.automation_version_id)
            .where(CatalogAutomationVersionRecord.automation_id == automation_id)).all()
        return {linha.automation_version_id: linha for linha in linhas}

    def criar_publicacao(self, *, id: str, version_id: int, package_id: str, tipo: str, chave: str, versao: str,
                         envelope: dict[str, Any], manifesto_sha256: str, key_id: str, declaracao_sequencia: int,
                         pedido_id: str | None, assinada_por: int | None, oid: str | None, agora: datetime) -> PublicacaoRecord:
        linha = PublicacaoRecord(id=id, automation_version_id=version_id, package_id=package_id, tipo=tipo, chave=chave,
                                 versao=versao, envelope=envelope, manifesto_sha256=manifesto_sha256, key_id=key_id,
                                 declaracao_sequencia=declaracao_sequencia, pedido_id=pedido_id, assinada_por=assinada_por,
                                 conta_microsoft_oid=oid, assinada_em=agora)
        self.db.add(linha)
        self.db.flush()
        return linha

    def marcar_pacote_assinado(self, package_id: str, *, assinatura: str, key_id: str) -> None:
        pacote = self.db.get(AutomationPackageRecord, package_id)
        pacote.signature, pacote.signature_algorithm, pacote.signing_key_id = assinatura, ALG, key_id
        self.db.flush()

    # -- pedidos de assinatura -----------------------------------------------------------------------
    def criar_pedido(self, *, id: str, version_id: int, manifesto: dict[str, Any], manifesto_sha256: str,
                     criado_por: int | None, agora: datetime, expira_em: datetime, ip: str | None) -> PedidoDeAssinaturaRecord:
        pedido = PedidoDeAssinaturaRecord(id=id, automation_version_id=version_id, manifesto=manifesto,
                                          manifesto_sha256=manifesto_sha256, criado_por=criado_por, criado_em=agora,
                                          expira_em=expira_em, ip=ip)
        self.db.add(pedido)
        self.db.flush()
        return pedido

    def pedido(self, pedido_id: str, travar: bool = False) -> PedidoDeAssinaturaRecord | None:
        consulta = select(PedidoDeAssinaturaRecord).where(PedidoDeAssinaturaRecord.id == pedido_id)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def pedido_pelo_hash(self, version_id: int, manifesto_sha256: str, travar: bool = False) -> PedidoDeAssinaturaRecord | None:
        """O pedido desta versão com este manifesto (assinado no PC, o envelope traz só o manifesto)."""
        consulta = (select(PedidoDeAssinaturaRecord)
                    .where(PedidoDeAssinaturaRecord.automation_version_id == version_id,
                           PedidoDeAssinaturaRecord.manifesto_sha256 == manifesto_sha256)
                    .order_by(PedidoDeAssinaturaRecord.criado_em.desc()).limit(1))
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def ultimas_assinaturas(self, limite: int) -> list[dict[str, Any]]:
        """O histórico: cada pedido que foi à Microsoft e voltou (assinado ou recusado)."""
        linhas = self.db.execute(
            select(PedidoDeAssinaturaRecord, CatalogAutomationVersionRecord.version, CatalogAutomationRecord.id,
                   CatalogAutomationRecord.name, AccessUserRecord.name, PublicacaoRecord.key_id)
            .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == PedidoDeAssinaturaRecord.automation_version_id)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .outerjoin(AccessUserRecord, AccessUserRecord.id == PedidoDeAssinaturaRecord.criado_por)
            .outerjoin(PublicacaoRecord, PublicacaoRecord.pedido_id == PedidoDeAssinaturaRecord.id)
            .where(PedidoDeAssinaturaRecord.resultado.is_not(None))
            .order_by(PedidoDeAssinaturaRecord.usado_em.desc().nullslast()).limit(limite)).all()
        return [{"quando": _iso(p.usado_em), "automation_id": automation_id, "automacao": nome, "versao_id": p.automation_version_id,
                 "versao": versao, "resultado": p.resultado, "motivo": p.motivo, "codigo": p.codigo, "key_id": key_id,
                 "hash_do_manifesto": p.manifesto_sha256, "quem": quem}
                for p, versao, automation_id, nome, quem, key_id in linhas]

    # -- declarações de chaves -----------------------------------------------------------------------
    def declaracao_vigente(self) -> DeclaracaoDeChavesRecord | None:
        return self.db.scalar(select(DeclaracaoDeChavesRecord).order_by(DeclaracaoDeChavesRecord.sequencia.desc()).limit(1))

    def maior_sequencia(self) -> int:
        return int(self.db.scalar(select(func.max(DeclaracaoDeChavesRecord.sequencia))) or 0)

    def criar_declaracao(self, *, id: str, sequencia: int, emitida_em: datetime, valida_ate: datetime, raiz_key_id: str,
                         documento: str, documento_sha256: str, chaves: list[dict[str, str]], enviada_por: int | None,
                         agora: datetime) -> DeclaracaoDeChavesRecord:
        linha = DeclaracaoDeChavesRecord(id=id, sequencia=sequencia, emitida_em=emitida_em, valida_ate=valida_ate,
                                         raiz_key_id=raiz_key_id, documento=documento, documento_sha256=documento_sha256,
                                         chaves=chaves, enviada_por=enviada_por, enviada_em=agora)
        self.db.add(linha)
        self.db.flush()
        return linha

    def declaracoes(self, limite: int) -> list[dict[str, Any]]:
        linhas = self.db.execute(select(DeclaracaoDeChavesRecord, AccessUserRecord.name)
                                 .outerjoin(AccessUserRecord, AccessUserRecord.id == DeclaracaoDeChavesRecord.enviada_por)
                                 .order_by(DeclaracaoDeChavesRecord.sequencia.desc()).limit(limite)).all()
        return [{"sequencia": d.sequencia, "emitida_em": _iso(d.emitida_em), "valida_ate": _iso(d.valida_ate),
                 "enviada_em": _iso(d.enviada_em), "enviada_por": quem, "chaves": d.chaves, "raiz_key_id": d.raiz_key_id}
                for d, quem in linhas]

    # -- pedidos de declaração -----------------------------------------------------------------------
    def criar_pedido_de_declaracao(self, *, id: str, sequencia: int, documento: dict[str, Any], criado_por: int | None,
                                   oid: str | None, agora: datetime) -> PedidoDeDeclaracaoRecord:
        linha = PedidoDeDeclaracaoRecord(id=id, sequencia=sequencia, documento=documento, criado_por=criado_por,
                                         conta_microsoft_oid=oid, criado_em=agora)
        self.db.add(linha)
        self.db.flush()
        return linha

    def pedido_de_declaracao(self, pedido_id: str) -> PedidoDeDeclaracaoRecord | None:
        return self.db.get(PedidoDeDeclaracaoRecord, pedido_id)

    def pedidos_de_declaracao(self, limite: int) -> list[dict[str, Any]]:
        linhas = self.db.execute(select(PedidoDeDeclaracaoRecord, AccessUserRecord.name)
                                 .outerjoin(AccessUserRecord, AccessUserRecord.id == PedidoDeDeclaracaoRecord.criado_por)
                                 .order_by(PedidoDeDeclaracaoRecord.criado_em.desc()).limit(limite)).all()
        return [{"id": p.id, "sequencia": p.sequencia, "criado_em": _iso(p.criado_em), "criado_por": quem,
                 "chaves": [{"key_id": c["key_id"], "papel": c["papel"]} for c in (p.documento or {}).get("chaves", [])]}
                for p, quem in linhas]
