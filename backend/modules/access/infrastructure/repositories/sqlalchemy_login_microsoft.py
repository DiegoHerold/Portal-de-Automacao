"""Login com conta Microsoft (27/11/2026): fluxos em andamento (do login e da publicação assinada),
códigos de troca e o vínculo (tid, oid)."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.access.infrastructure.orm.models import (
    AccessUserRecord,
    MicrosoftFluxoRecord,
    MicrosoftTrocaRecord,
    ServiceAccountRecord,
)


class SqlAlchemyLoginMicrosoft:
    def __init__(self, db: Session) -> None:
        self.db = db

    # -- pessoas ----------------------------------------------------------------------------------
    def usuario(self, user_id: int) -> AccessUserRecord | None:
        return self.db.get(AccessUserRecord, user_id)

    def usuario_por_microsoft(self, tenant_id: str, object_id: str) -> AccessUserRecord | None:
        return self.db.scalar(select(AccessUserRecord).where(
            func.lower(AccessUserRecord.microsoft_tenant_id) == tenant_id.lower(),
            func.lower(AccessUserRecord.microsoft_object_id) == object_id.lower()))

    def usuarios_por_email(self, email: str) -> list[AccessUserRecord]:
        """Todas as pessoas com esse e-mail (sem diferenciar maiúsculas); o caso de uso exige uma só."""
        return list(self.db.scalars(select(AccessUserRecord).where(func.lower(AccessUserRecord.email) == email.strip().lower())))

    def e_tecnico(self, user_id: int) -> bool:
        return self.db.scalar(select(ServiceAccountRecord.id).where(ServiceAccountRecord.user_id == user_id)) is not None

    def ligar(self, user: AccessUserRecord, tenant_id: str, object_id: str, agora: datetime) -> bool:
        """Grava o par. ``False`` se outra pessoa ficou com ele (índice único) no meio do caminho."""
        try:
            with self.db.begin_nested():
                user.microsoft_tenant_id, user.microsoft_object_id, user.microsoft_ligado_em = tenant_id, object_id, agora
                self.db.flush()
        except IntegrityError:
            self.db.refresh(user)
            return False
        return True

    def desligar(self, user: AccessUserRecord) -> None:
        user.microsoft_tenant_id = user.microsoft_object_id = user.microsoft_ligado_em = None
        self.db.flush()

    # -- fluxos -----------------------------------------------------------------------------------
    def criar_fluxo(self, *, state_hash: str, vinculo_hash: str, nonce: str, code_verifier: str, finalidade: str,
                    user_id: int | None, destino: str | None, agora: datetime, expira_em: datetime,
                    ip: str | None, referencia: str | None = None) -> MicrosoftFluxoRecord:
        fluxo = MicrosoftFluxoRecord(id=f"msf_{uuid4().hex[:24]}", state_hash=state_hash, vinculo_hash=vinculo_hash, nonce=nonce,
                                     code_verifier=code_verifier, finalidade=finalidade, user_id=user_id, destino=destino,
                                     referencia=referencia, criado_em=agora, expira_em=expira_em, ip=ip)
        self.db.add(fluxo)
        self.db.flush()
        return fluxo

    def fluxo_por_state(self, state_hash: str, travar: bool = False) -> MicrosoftFluxoRecord | None:
        consulta = select(MicrosoftFluxoRecord).where(MicrosoftFluxoRecord.state_hash == state_hash)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def usar_fluxo(self, fluxo: MicrosoftFluxoRecord, agora: datetime) -> None:
        fluxo.usado_em, fluxo.nonce, fluxo.code_verifier = agora, None, None
        self.db.flush()

    # -- códigos de troca -------------------------------------------------------------------------
    def criar_troca(self, *, hash: str, user_id: int, destino: str | None, agora: datetime, expira_em: datetime,
                    ip: str | None) -> MicrosoftTrocaRecord:
        troca = MicrosoftTrocaRecord(id=f"mst_{uuid4().hex[:24]}", hash=hash, user_id=user_id, destino=destino, criado_em=agora,
                                     expira_em=expira_em, ip=ip)
        self.db.add(troca)
        self.db.flush()
        return troca

    def troca_por_hash(self, hash: str, travar: bool = False) -> MicrosoftTrocaRecord | None:
        consulta = select(MicrosoftTrocaRecord).where(MicrosoftTrocaRecord.hash == hash)
        return self.db.scalar(consulta.with_for_update() if travar else consulta)

    def usar_troca(self, troca: MicrosoftTrocaRecord, agora: datetime) -> None:
        troca.usado_em = agora
        self.db.flush()

    def invalidar_trocas(self, user_id: int, agora: datetime) -> int:
        r = self.db.execute(update(MicrosoftTrocaRecord).where(MicrosoftTrocaRecord.user_id == user_id,
                                                               MicrosoftTrocaRecord.usado_em.is_(None)).values(usado_em=agora))
        self.db.flush()
        return int(r.rowcount or 0)

    def apagar_vencidos(self, antes: datetime) -> int:
        """Fluxos e códigos vencidos há mais de uma hora saem do banco (nada deles serve mais)."""
        total = 0
        for modelo in (MicrosoftFluxoRecord, MicrosoftTrocaRecord):
            r = self.db.execute(delete(modelo).where(or_(modelo.expira_em < antes, modelo.usado_em < antes)))
            total += int(r.rowcount or 0)
        self.db.flush()
        return total
