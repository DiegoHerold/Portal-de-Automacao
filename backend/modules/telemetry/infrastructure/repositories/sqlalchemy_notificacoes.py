"""Notificações (ADR-095): preferências, ocorrências, avisos por pessoa e a leitura do que aconteceu."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from modules.telemetry.domain.notificacoes import Destino, Ocorrencia, Pessoa, escolhas_de, endereco_valido
from modules.telemetry.infrastructure.orm.models import (
    ExecutionEventRecord,
    NotificationDeliveryRecord,
    NotificationPreferenceRecord,
    NotificationRecord,
)

GESTORES = ("admin", "manager")
# Distribuição criada antes da janela ainda pode terminar dentro dela.
JANELA_EXTRA = timedelta(days=7)
FINAIS = ("succeeded", "partially_succeeded", "failed", "cancelled", "timed_out")


def _slug(usuario: Any) -> str | None:
    return getattr(getattr(usuario, "role", None), "slug", None)


class SqlAlchemyNotificacoes:
    def __init__(self, db: Session, distribui: Any = None) -> None:
        self.db = db
        # (usuario) -> bool: tem "Máquinas › Gerenciar" (quem distribui versões). Sem ele, ninguém escolhe distribuição.
        self.distribui = distribui or (lambda _u: False)

    # --- preferências -------------------------------------------------------------------
    def preferencia(self, user_id: int) -> tuple[dict[str, Any] | None, str | None]:
        """As escolhas gravadas por evento (None: nunca gravou) e o e-mail de destino escolhido."""
        linha = self.db.get(NotificationPreferenceRecord, user_id)
        if linha is None:
            return None, None
        return (dict(linha.eventos) if linha.eventos is not None else None), linha.email_destino

    def gravar_preferencia(self, user_id: int, eventos: dict[str, Any], email_destino: str | None) -> None:
        linha = self.db.get(NotificationPreferenceRecord, user_id)
        if linha is None:
            linha = NotificationPreferenceRecord(user_id=user_id, tipos=[], fila_minutos=30)
            self.db.add(linha)
        linha.eventos = eventos
        linha.email_destino = email_destino
        self.db.flush()

    def restaurar_padrao(self, user_id: int) -> None:
        linha = self.db.get(NotificationPreferenceRecord, user_id)
        if linha is not None:
            linha.eventos = None
            self.db.flush()

    def _pessoa(self, usuario: Any, pref: Any) -> Pessoa:
        gestor = _slug(usuario) in GESTORES
        distribui = bool(self.distribui(usuario))
        return Pessoa(usuario.id, usuario.email, gestor, distribui,
                      escolhas_de(pref.eventos if pref is not None else None, gestor, distribui),
                      pref.email_destino if pref is not None else None)

    def pessoas(self) -> list[tuple[Pessoa, Any]]:
        """Todas as pessoas ativas, com a escolha de cada uma (ou o padrão do perfil) e o registro do usuário."""
        from modules.access.infrastructure.orm.models import AccessUserRecord

        linhas = self.db.execute(
            select(AccessUserRecord, NotificationPreferenceRecord)
            .outerjoin(NotificationPreferenceRecord, NotificationPreferenceRecord.user_id == AccessUserRecord.id)
            .where(AccessUserRecord.is_active.is_(True), AccessUserRecord.status == "active")
            .order_by(AccessUserRecord.id)
        ).all()
        return [(self._pessoa(usuario, pref), usuario) for usuario, pref in linhas]

    def pessoa(self, user_id: int) -> tuple[Pessoa, Any] | None:
        from modules.access.infrastructure.orm.models import AccessUserRecord

        usuario = self.db.get(AccessUserRecord, user_id)
        if usuario is None or not usuario.is_active or usuario.status != "active":
            return None
        return self._pessoa(usuario, self.db.get(NotificationPreferenceRecord, user_id)), usuario

    # --- ocorrências e avisos ------------------------------------------------------------
    def registradas(self, chaves: list[str]) -> set[str]:
        if not chaves:
            return set()
        return set(self.db.scalars(select(NotificationRecord.chave).where(NotificationRecord.chave.in_(chaves))))

    def registrar(self, ocorrencia: Ocorrencia, destinos: list[Destino] | list[tuple[int, str | None]]) -> bool:
        """Grava a ocorrência e um aviso por pessoa (no portal e/ou por e-mail). Se a chave já existe, nada.
        Aceita também ``(user_id, email)`` (aviso de fluxo: sempre no portal, e-mail se houver endereço)."""
        novo_id = f"ntf_{uuid4().hex}"
        criado = self.db.execute(insert(NotificationRecord).values(
            id=novo_id, chave=ocorrencia.chave, tipos=sorted(ocorrencia.tipos), titulo=ocorrencia.titulo[:300],
            texto=ocorrencia.texto, link=ocorrencia.link, automation_id=ocorrencia.automation_id,
            execution_id=ocorrencia.execution_id, quando=ocorrencia.quando,
        ).on_conflict_do_nothing(index_elements=["chave"]).returning(NotificationRecord.id)).scalar()
        if criado is None:
            return False
        for d in destinos:
            destino = d if isinstance(d, Destino) else Destino(int(d[0]), True, endereco_valido(d[1]))
            if not destino.portal and not destino.email:
                continue
            self.db.execute(insert(NotificationDeliveryRecord).values(
                id=f"ntd_{uuid4().hex}", notification_id=criado, user_id=destino.user_id, email=destino.email,
                no_portal=destino.portal, email_status="pendente" if destino.email else "desligado",
                lida_em=None if destino.portal else func.now(),
            ).on_conflict_do_nothing(index_elements=["notification_id", "user_id"]))
        self.db.flush()
        return True

    def nao_lidas(self, user_id: int) -> int:
        return int(self.db.scalar(select(func.count()).select_from(NotificationDeliveryRecord).where(
            NotificationDeliveryRecord.user_id == user_id, NotificationDeliveryRecord.no_portal.is_(True),
            NotificationDeliveryRecord.lida_em.is_(None))) or 0)

    def do_usuario(self, user_id: int, limite: int, *, so_nao_lidas: bool = False,
                   antes: str | None = None) -> tuple[list[dict[str, Any]], int, str | None]:
        """Os avisos do sininho, do mais novo; ``antes``: o cursor da página anterior (carregar mais)."""
        filtro = [NotificationDeliveryRecord.user_id == user_id, NotificationDeliveryRecord.no_portal.is_(True)]
        if so_nao_lidas:
            filtro.append(NotificationDeliveryRecord.lida_em.is_(None))
        if antes:
            ref = self.db.execute(select(NotificationRecord.quando, NotificationDeliveryRecord.id)
                                  .join(NotificationRecord, NotificationRecord.id == NotificationDeliveryRecord.notification_id)
                                  .where(NotificationDeliveryRecord.id == antes, NotificationDeliveryRecord.user_id == user_id)
                                  ).one_or_none()
            if ref is not None:
                filtro.append(or_(NotificationRecord.quando < ref[0],
                                  (NotificationRecord.quando == ref[0]) & (NotificationDeliveryRecord.id < ref[1])))
        linhas = self.db.execute(
            select(NotificationDeliveryRecord, NotificationRecord)
            .join(NotificationRecord, NotificationRecord.id == NotificationDeliveryRecord.notification_id)
            .where(*filtro)
            .order_by(NotificationRecord.quando.desc(), NotificationDeliveryRecord.id.desc()).limit(limite + 1)
        ).all()
        mais = len(linhas) > limite
        linhas = linhas[:limite]
        situacoes = self._situacoes([n for _, n in linhas])
        avisos = [{
            "id": d.id, "evento": (list(n.tipos or []) or [None])[0], "tipos": list(n.tipos or []), "titulo": n.titulo,
            "texto": n.texto, "link": n.link, "quando": n.quando.isoformat(), "lida": d.lida_em is not None,
            "automation_id": n.automation_id, "execution_id": n.execution_id, "chave": n.chave,
            "situacao_atual": situacoes.get(n.id),
        } for d, n in linhas]
        return avisos, self.nao_lidas(user_id), (linhas[-1][0].id if mais and linhas else None)

    def _situacoes(self, notificacoes: list[NotificationRecord]) -> dict[str, str]:
        """Pendência que já não espera ninguém (a execução terminou, ou a espera acabou): o sininho diz que foi
        resolvida, para ninguém tentar agir à toa. Só lê; não muda a pendência."""
        from modules.orchestration.infrastructure.orm.models import OrchestrationExecutionRecord

        de_intervencao = [n for n in notificacoes if "intervencao" in (n.tipos or []) and n.execution_id]
        if not de_intervencao:
            return {}
        finais = dict(self.db.execute(
            select(OrchestrationExecutionRecord.id, OrchestrationExecutionRecord.status)
            .where(OrchestrationExecutionRecord.id.in_({n.execution_id for n in de_intervencao}))).all())
        esperas = {n.chave.removeprefix("pessoa:") for n in de_intervencao if n.chave.startswith("pessoa:")}
        encerradas = self._esperas_encerradas(esperas) if esperas else set()
        saida = {}
        for n in de_intervencao:
            if finais.get(n.execution_id) in FINAIS:
                saida[n.id] = "encerrada"
            elif n.chave.removeprefix("pessoa:") in encerradas:
                saida[n.id] = "resolvida"
        return saida

    def _esperas_encerradas(self, chaves: set[str]) -> set[str]:
        from modules.telemetry.infrastructure.orm.models import AttemptPauseRecord

        saida = set()
        for chave in chaves:
            tentativa, _, seq = chave.rpartition(":")
            if not seq.isdigit():
                continue
            fim = self.db.scalar(select(AttemptPauseRecord.ended_at).where(
                AttemptPauseRecord.execution_attempt_id == tentativa, AttemptPauseRecord.start_sequence == int(seq)))
            if fim is not None:
                saida.add(chave)
        return saida

    def marcar(self, user_id: int, ids: list[str] | None, lida: bool, agora: datetime) -> int:
        """Lida ou não lida (só o estado do aviso: a pendência e a execução não mudam). ``ids`` None: todas."""
        filtro = [NotificationDeliveryRecord.user_id == user_id, NotificationDeliveryRecord.no_portal.is_(True)]
        if ids is not None:
            filtro.append(NotificationDeliveryRecord.id.in_(ids))
        filtro.append(NotificationDeliveryRecord.lida_em.is_(None) if lida else NotificationDeliveryRecord.lida_em.is_not(None))
        r = self.db.execute(update(NotificationDeliveryRecord).where(*filtro).values(lida_em=agora if lida else None))
        self.db.flush()
        return int(r.rowcount or 0)

    def marcar_lidas(self, user_id: int, ids: list[str] | None, agora: datetime) -> int:
        return self.marcar(user_id, ids, True, agora)

    # --- envio por e-mail ----------------------------------------------------------------
    def pendentes(self, limite: int) -> list[tuple[NotificationDeliveryRecord, NotificationRecord]]:
        return list(self.db.execute(
            select(NotificationDeliveryRecord, NotificationRecord)
            .join(NotificationRecord, NotificationRecord.id == NotificationDeliveryRecord.notification_id)
            .where(NotificationDeliveryRecord.email_status == "pendente")
            .order_by(NotificationDeliveryRecord.created_at).limit(limite).with_for_update(skip_locked=True,
                                                                                          of=NotificationDeliveryRecord)
        ).all())


class SqlAlchemyLeituraDeOcorrencias:
    """O que aconteceu desde ``desde``: execuções que terminaram, atenções, distribuições, máquinas e fila."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def solicitantes(self, ids: list[str]) -> dict[str, int | None]:
        """Quem pediu cada execução: a pessoa do pedido; num agendamento, o dono do agendamento."""
        from modules.orchestration.infrastructure.orm.models import OrchestrationExecutionRecord
        from modules.orchestration.scheduling.infrastructure.orm.models import Schedule, ScheduleExecutionRecord

        if not ids:
            return {}
        saida: dict[str, int | None] = {}
        for execucao, pedido in self.db.execute(select(OrchestrationExecutionRecord.id, OrchestrationExecutionRecord.requested_by)
                                                .where(OrchestrationExecutionRecord.id.in_(ids))).all():
            saida[execucao] = int(pedido) if str(pedido or "").isdigit() else None
        sem_pessoa = [e for e in ids if saida.get(e) is None]
        if sem_pessoa:
            for execucao, dono in self.db.execute(
                    select(ScheduleExecutionRecord.execution_id, Schedule.created_by)
                    .join(Schedule, Schedule.id == ScheduleExecutionRecord.schedule_id)
                    .where(ScheduleExecutionRecord.execution_id.in_(sem_pessoa))).all():
                if str(dono or "").isdigit():
                    saida[execucao] = int(dono)
        return saida

    def _contagem_de_itens(self, ids: list[str]) -> dict[str, dict[str, int]]:
        """Quantos itens terminaram em cada situação, por execução (o aviso resume, sem um por item)."""
        if not ids:
            return {}
        situacao = ExecutionEventRecord.payload["payload"]["situacao"].astext
        saida: dict[str, dict[str, int]] = {}
        for execucao, sit, n in self.db.execute(
                select(ExecutionEventRecord.execution_id, situacao, func.count())
                .where(ExecutionEventRecord.execution_id.in_(ids), ExecutionEventRecord.event_type == "automation.event",
                       ExecutionEventRecord.payload["type"].astext == "item.concluido")
                .group_by(ExecutionEventRecord.execution_id, situacao)).all():
            conta = saida.setdefault(execucao, {"total": 0})
            conta[str(sit or "ok")] = int(n)
            conta["total"] += int(n)
        return saida

    def _automacao_das_execucoes(self, ids: list[str]) -> dict[str, tuple[int, str]]:
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord, CatalogAutomationVersionRecord
        from modules.orchestration.infrastructure.orm.models import TaskExecutionRecord

        if not ids:
            return {}
        linhas = self.db.execute(
            select(TaskExecutionRecord.execution_id, CatalogAutomationRecord.id, CatalogAutomationRecord.name)
            .join(CatalogAutomationVersionRecord, CatalogAutomationVersionRecord.id == TaskExecutionRecord.automation_version_id)
            .join(CatalogAutomationRecord, CatalogAutomationRecord.id == CatalogAutomationVersionRecord.automation_id)
            .where(TaskExecutionRecord.execution_id.in_(ids))
        ).all()
        return {e: (a, n) for e, a, n in linhas}

    def terminadas(self, desde: datetime) -> list[dict[str, Any]]:
        from modules.orchestration.infrastructure.orm.models import OrchestrationExecutionRecord

        execucoes = list(self.db.scalars(
            select(OrchestrationExecutionRecord)
            .where(OrchestrationExecutionRecord.status.in_(FINAIS), OrchestrationExecutionRecord.completed_at >= desde)
            .order_by(OrchestrationExecutionRecord.completed_at)
        ))
        ids = [e.id for e in execucoes]
        nomes = self._automacao_das_execucoes(ids)
        quem = self.solicitantes(ids)
        itens = self._contagem_de_itens(ids)
        return [{"execution_id": e.id, "situacao": e.status, "quando": e.completed_at, "falha": e.failure_summary,
                 "automation_id": nomes.get(e.id, (None, None))[0], "automacao": nomes.get(e.id, (None, None))[1],
                 "solicitante": quem.get(e.id), "itens": itens.get(e.id, {})}
                for e in execucoes]

    def comunicacao(self, agora: datetime) -> list[dict[str, Any]]:
        """Execuções diretas rodando sem comunicação há 30 s, ou com cancelamento sem resposta há 2 min."""
        from modules.dispatch.domain.comunicacao import AVISO_SEM_COMUNICACAO, PRAZO_DO_CANCELAMENTO
        from modules.dispatch.infrastructure.repositories.sqlalchemy_job_tokens import SqlAlchemyDirectCommandStore
        from modules.telemetry.infrastructure.repositories.sqlalchemy_painel import SqlAlchemyPainelReader

        rodando = [r for r in SqlAlchemyPainelReader(self.db).rodando() if r["modo"] == "direct"]
        if not rodando:
            return []
        paradas = SqlAlchemyDirectCommandStore(self.db).paradas_pedidas([r["tentativa_id"] for r in rodando])
        quem = self.solicitantes([r["execucao_id"] for r in rodando])
        saida = []
        for r in rodando:
            base = {"execution_id": r["execucao_id"], "attempt_id": r["tentativa_id"], "automation_id": r["automation_id"],
                    "automacao": r["automacao"], "solicitante": quem.get(r["execucao_id"])}
            parada = paradas.get(r["tentativa_id"])
            if parada and parada["tipo"] == "cancelar" and agora - parada["pedido_em"] >= PRAZO_DO_CANCELAMENTO:
                saida.append({**base, "tipo": "cancelamento_sem_resposta", "recebido": bool(parada["recebido_em"]),
                              "desde": parada["pedido_em"]})
            elif r["sinal_da_instancia"] is not None and agora - r["sinal_da_instancia"] >= AVISO_SEM_COMUNICACAO:
                saida.append({**base, "tipo": "sem_comunicacao", "desde": r["sinal_da_instancia"]})
        return saida

    def atencoes(self, desde: datetime) -> list[dict[str, Any]]:
        linhas = self.db.execute(
            select(ExecutionEventRecord.execution_id, ExecutionEventRecord.payload, ExecutionEventRecord.occurred_at)
            .where(ExecutionEventRecord.event_type == "automation.event",
                   ExecutionEventRecord.payload["type"].astext == "atencao",
                   ExecutionEventRecord.received_at >= desde)
            .order_by(ExecutionEventRecord.received_at)
        ).all()
        ids = list({e for e, _, _ in linhas})
        nomes = self._automacao_das_execucoes(ids)
        quem = self.solicitantes(ids)
        saida = []
        for execucao, payload, quando in linhas:
            corpo = (payload or {}).get("payload") or {}
            saida.append({"execution_id": execucao, "item": corpo.get("item"), "motivo": corpo.get("motivo"),
                          "quando": quando, "automation_id": nomes.get(execucao, (None, None))[0],
                          "automacao": nomes.get(execucao, (None, None))[1], "solicitante": quem.get(execucao)})
        return saida

    def responsaveis(self, ids: list[str]) -> dict[str, frozenset[int]]:
        """Quem foi apontado para resolver as pendências de cada execução (os destinatários do aviso da pendência)."""
        from modules.access.infrastructure.orm.models import AccessUserRecord
        from modules.orchestration.pendencias.modelos import PendenciaAvisoRecord

        if not ids:
            return {}
        enderecos: dict[str, set[str]] = {}
        for execucao, destinatarios in self.db.execute(select(PendenciaAvisoRecord.execution_id,
                                                              PendenciaAvisoRecord.destinatarios)
                                                       .where(PendenciaAvisoRecord.execution_id.in_(ids))).all():
            enderecos.setdefault(execucao, set()).update(str(d).strip().lower() for d in destinatarios or [] if d)
        todos = set().union(*enderecos.values()) if enderecos else set()
        if not todos:
            return {}
        por_email = {str(e).lower(): uid for uid, e in self.db.execute(
            select(AccessUserRecord.id, AccessUserRecord.email).where(func.lower(AccessUserRecord.email).in_(todos))).all()}
        return {e: frozenset(por_email[x] for x in lista if x in por_email) for e, lista in enderecos.items()}

    def distribuicoes_terminadas(self, desde: datetime) -> list[dict[str, Any]]:
        """Distribuições que acabaram (nenhuma máquina ainda na fila ou preparando), com o resultado consolidado."""
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord
        from modules.fleet.domain import distribuicao as dominio
        from modules.fleet.infrastructure.orm.models import DistribuicaoMaquinaRecord, DistribuicaoRecord

        dists = list(self.db.scalars(select(DistribuicaoRecord).where(
            DistribuicaoRecord.cancelada_em.is_(None), DistribuicaoRecord.criada_em >= desde - JANELA_EXTRA)))
        if not dists:
            return []
        linhas: dict[str, list[Any]] = {}
        for linha in self.db.scalars(select(DistribuicaoMaquinaRecord).where(
                DistribuicaoMaquinaRecord.distribuicao_id.in_([d.id for d in dists]))):
            linhas.setdefault(linha.distribuicao_id, []).append(linha)
        nomes = dict(self.db.execute(select(CatalogAutomationRecord.id, CatalogAutomationRecord.name)
                                     .where(CatalogAutomationRecord.id.in_({d.automation_id for d in dists}))).all())
        saida = []
        for d in dists:
            estados = [x.estado for x in linhas.get(d.id, [])]
            situacao = dominio.situacao(estados, cancelada=False)
            if situacao not in (dominio.CONCLUIDA, dominio.COM_PROBLEMAS):
                continue
            quando = max((x.terminado_em for x in linhas.get(d.id, []) if x.terminado_em), default=None)
            if quando is None or quando < desde:
                continue
            saida.append({"id": d.id, "situacao": situacao, "automation_id": d.automation_id,
                          "automacao": nomes.get(d.automation_id), "versao": d.versao, "criada_por": d.criada_por,
                          "prontas": sum(1 for e in estados if e == dominio.PRONTA),
                          "falhas": sum(1 for e in estados if e in dominio.PODEM_TENTAR_DE_NOVO), "quando": quando})
        return saida

    def maquinas_monitoradas(self) -> list[dict[str, Any]]:
        """As máquinas que deveriam estar disponíveis: ativas, com um Portal Biason aprovado e habilitado, fora de
        manutenção (ou com instância do modo direto). Desligada de propósito (inativa, removida, em manutenção ou
        desabilitada) não vira aviso."""
        from modules.fleet.infrastructure.orm.models import AgentRecord, DirectInstanceRecord, MachineRecord

        maquinas = {m.id: m for m in self.db.scalars(select(MachineRecord).where(MachineRecord.status == "ativa"))}
        online: dict[str, bool] = {}
        for agente in self.db.scalars(select(AgentRecord).where(AgentRecord.machine_id.in_(list(maquinas)))):
            if not agente.enabled or agente.administrative_status not in ("enabled", "active") \
                    or getattr(agente, "identity_status", "aprovada") != "aprovada":
                continue
            online[agente.machine_id] = online.get(agente.machine_id, False) or agente.connectivity_status == "online"
        for instancia in self.db.scalars(select(DirectInstanceRecord).where(DirectInstanceRecord.machine_id.in_(list(maquinas)))):
            online.setdefault(instancia.machine_id, False)
        return [{"id": mid, "nome": maquinas[mid].name, "online": on} for mid, on in online.items()]

    def esperas_por_pessoa(self) -> list[dict[str, Any]]:
        """Execuções esperando uma pessoa agora (ADR-094)."""
        from modules.telemetry.infrastructure.repositories.esperas_por_pessoa import abertas

        return abertas(self.db)

    def ultimos_sinais(self) -> dict[str, datetime]:
        """Último sinal de cada máquina: o mais recente entre os agentes e as instâncias diretas dela."""
        from modules.fleet.infrastructure.orm.models import AgentRecord, DirectInstanceRecord

        sinais: dict[str, datetime] = {}
        for maquina, quando in [
            *self.db.execute(select(AgentRecord.machine_id, func.max(AgentRecord.last_seen_at))
                             .where(AgentRecord.machine_id.is_not(None)).group_by(AgentRecord.machine_id)).all(),
            *self.db.execute(select(DirectInstanceRecord.machine_id, func.max(DirectInstanceRecord.last_seen_at))
                             .where(DirectInstanceRecord.machine_id.is_not(None)).group_by(DirectInstanceRecord.machine_id)).all(),
        ]:
            if quando is not None and (maquina not in sinais or quando > sinais[maquina]):
                sinais[maquina] = quando
        return sinais

    def ultimo_inicio(self) -> datetime | None:
        from modules.orchestration.infrastructure.orm.models import ExecutionAttemptRecord

        return self.db.scalar(select(func.max(ExecutionAttemptRecord.started_at)))
