"""Rotas HTTPS do Agent para a tentativa (``contracts/enrollment/v1/README.md``), sempre com a sessão.

- ``GET /api/v1/agent-gateway/attempts/{id}/input``: parâmetros e itens do job, montados pela mesma
  função do modo direto (``entrada_do_job``), no formato de ``attempt-input.schema.json``. Só depois do
  commit (committed, preparing, running).
- ``GET /api/v1/agent-gateway/attempts/{id}/package``: o pacote publicado da versão, só se a publicação
  passa na cadeia inteira (``verificar_publicacao``: raiz do repositório, declaração vigente, envelope
  assinado, tamanho e SHA-256 do pacote e de cada arquivo); senão ``409`` com o código e
  ``agent.tentativa.recusada`` na auditoria. O Portal sempre serve os bytes (nunca redireciona ao
  armazenamento; no S3, baixa para um arquivo temporário, confere e serve). Aceita ``Range`` (206 com
  ``Content-Range``; 416 fora do tamanho), para o Agent retomar um download interrompido; o
  ``X-Content-SHA256`` vale para o arquivo inteiro. Desde a oferta (o Agent pode preparar antes do commit).
- ``GET /api/v1/agent-gateway/attempts/{id}/package/manifesto``: o envelope assinado do pacote
  (``contracts/release/v1/manifesto-assinado``), com as mesmas regras da tentativa.
- ``GET /api/v1/agent-gateway/confianca/declaracao``: a declaração de chaves vigente, como chegou.
- ``PUT /api/v1/agent-gateway/uploads/{upload_session_id}``: os bytes de um artefato (print, log,
  saída) da sessão de upload que este Agent e esta instância abriram com o ``artifact.created``. 403
  outro dono (ou sessão inexistente), 409 artefato já disponível, 413 grande demais, 422 vencida.

A tentativa tem de ser do Agent **e** da instância da sessão. Recusas: 401 sem sessão, 403 tentativa
que não é desta sessão (inclusive inexistente: não se diz qual), 409 fora do estado. O motivo vai para
a auditoria (``agent.tentativa.recusada``), nunca para fora. Nada de token na URL.
"""

from __future__ import annotations

import logging
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.outbound import strict_outbound
from infrastructure.config import get_settings
from infrastructure.database import get_session_factory
from infrastructure.storage import get_package_storage
from modules.dispatch.application.use_cases.entrega_agent import (
    ESTADO,
    EntradaDaTentativa,
    PacoteDaTentativa,
    PacoteDaTentativaDoAgent,
    TentativaRecusada,
)
from modules.dispatch.infrastructure.repositories.sqlalchemy_entrega_agent import SqlAlchemyAgentAttemptReader
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.repositories import SqlAlchemyAuditEventRepository
from modules.governance.infrastructure.limites import ler_limite_em_bytes
from modules.shared.infrastructure import confianca
from modules.shared.infrastructure.contracts import ContractViolation, validate_document
from modules.storage.application.dto import StoreUploadedArtifactBytesCommand
from modules.storage.application.use_cases import StoreUploadedArtifactBytes
from modules.storage.domain.errors import ArtifactConflict, ArtifactNotFound, ArtifactSecurityError, StorageError
from modules.storage.infrastructure.adapters import build_storage_adapters

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])

ATTEMPT_INPUT = "enrollment/v1/attempt-input.schema.json"

def _erro(codigo: int, mensagem: str) -> JSONResponse:
    return JSONResponse(status_code=codigo, content={"erro": mensagem})


def _recusa(exc: TentativaRecusada) -> JSONResponse:
    if exc.tipo == ESTADO:
        return _erro(409, "tentativa fora do estado que esta rota aceita")
    return _erro(403, "tentativa não pertence a esta sessão")


def auditar_recusa(db: Any, request: Request, agente: AgentAutenticado, *, acao: str, recurso: str, motivo: str) -> None:
    """Recusa auditada com o motivo (que não vai na resposta)."""
    try:
        SqlAlchemyAuditEventRepository(db).append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="agent", actor_id=agente.agent_id, action=acao,
            resource_type=("execution_attempt" if acao.startswith("agent.tentativa")
                           else "agent_versao" if acao.startswith("agent.versao")
                           else "runtime" if acao.startswith("agent.runtime") else "upload_session"),
            resource_id=recurso[:80], metadata={"motivo": motivo, "rota": request.url.path[:200],
                                                "agent_instance_id": agente.agent_instance_id},
            ip=request.client.host if request.client else None, user_agent=request.headers.get("user-agent"),
            occurred_at=datetime.now(UTC)))
        db.commit()
    except Exception:  # noqa: BLE001 - auditoria não muda a resposta de recusa
        db.rollback()


@router.get("/attempts/{attempt_id}/input")
def entrada_da_tentativa(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                         fabrica: Any = Depends(get_session_factory)) -> Any:
    with fabrica() as db:
        try:
            entrada = EntradaDaTentativa(SqlAlchemyAgentAttemptReader(db)).execute(
                attempt_id=attempt_id, agent_id=agente.agent_id, agent_instance_id=agente.agent_instance_id)
        except TentativaRecusada as exc:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id, motivo=exc.motivo)
            return _recusa(exc)
    erro = validate_document(ATTEMPT_INPUT, entrada)
    if erro is not None:
        logger.error("entrada da tentativa %s fora do contrato: %s %s", attempt_id, erro.path, erro.message)
        if strict_outbound():
            raise ContractViolation(erro)
        return _erro(500, "entrada da tentativa fora do contrato")
    return entrada


@router.get("/attempts/{attempt_id}/package")
def pacote_da_tentativa(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                        fabrica: Any = Depends(get_session_factory)) -> Any:
    with fabrica() as db:
        try:
            pacote = PacoteDaTentativaDoAgent(SqlAlchemyAgentAttemptReader(db)).execute(
                attempt_id=attempt_id, agent_id=agente.agent_id, agent_instance_id=agente.agent_instance_id)
        except TentativaRecusada as exc:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id, motivo=exc.motivo)
            return _recusa(exc)
        return _servir_pacote(db, request, agente, pacote, "agent.tentativa.recusada", attempt_id)


def _apagar_temporario(caminho: Path) -> None:
    try:
        caminho.unlink(missing_ok=True)
    except OSError:
        logger.warning("arquivo temporário do pacote ficou em %s", caminho)


class _PacoteTemporario(FileResponse):
    """O pacote baixado do S3 para servir: o temporário some depois de qualquer resposta (200, 206, 400, 416 ou queda
    da conexão; a tarefa de fundo do ``FileResponse`` não roda nas recusas do ``Range``)."""

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            _apagar_temporario(Path(self.path))


def _servir_pacote(db: Any, request: Request, agente: AgentAutenticado, pacote: PacoteDaTentativa,
                   acao: str, recurso: str) -> Any:
    """Confere a publicação pela cadeia e serve os bytes (com ``Range``: o ``FileResponse`` responde 206/416).
    No S3, o arquivo vem para um temporário, que some depois da resposta."""
    armazenamento = get_package_storage()
    temporario = get_settings().storage_backend == "s3"
    try:
        caminho = armazenamento.open_local_path(pacote.bucket, pacote.object_key)
    except Exception:  # noqa: BLE001 - objeto ausente no S3 (ou o S3 fora): recusa como pacote indisponível
        logger.exception("pacote %s não veio do armazenamento", pacote.package_id)
        caminho = None
    if caminho is None or not caminho.is_file():
        if temporario and caminho is not None:
            _apagar_temporario(caminho)
        auditar_recusa(db, request, agente, acao=acao, recurso=recurso,
                       motivo=f"arquivo do pacote {pacote.package_id} não está no armazenamento")
        return _erro(409, "pacote indisponível")
    codigo = _conferir_publicacao(db, pacote, caminho)
    if codigo is not None:
        if temporario:
            _apagar_temporario(caminho)
        auditar_recusa(db, request, agente, acao=acao, recurso=recurso,
                       motivo=f"publicação do pacote {pacote.package_id} recusada: {codigo[0]} ({codigo[1]})"[:500])
        return JSONResponse(status_code=409, content={"erro": "pacote sem publicação assinada válida", "codigo": codigo[0]})
    cabecalhos = {"X-Content-SHA256": pacote.sha256} if pacote.sha256 else {}
    resposta = _PacoteTemporario if temporario else FileResponse
    return resposta(caminho, media_type="application/zip", filename=f"{pacote.package_id}.zip", headers=cabecalhos)


def _pacote_do_preparo(db: Any, agente: AgentAutenticado, chave: str, versao: str) -> PacoteDaTentativa | None:
    from modules.fleet.infrastructure.preparos import pacote_atribuido

    if not agente.machine_id or len(chave) > 100 or len(versao) > 64:
        return None
    package_id = pacote_atribuido(db, agente.machine_id, agente.agent_id, chave, versao)
    return SqlAlchemyAgentAttemptReader(db).pacote(package_id) if package_id else None


@router.get("/preparos/{chave}/{versao}/manifesto")
def manifesto_do_preparo(chave: str, versao: str, agente: AgentAutenticado = Depends(agent_autenticado),
                         fabrica: Any = Depends(get_session_factory)) -> Any:
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    with fabrica() as db:
        pacote = _pacote_do_preparo(db, agente, chave, versao)
        if pacote is None:
            return _erro(404, "versão indisponível para esta máquina")
        envelope, _, _ = montar_publicacao(db).para_o_agent(pacote.package_id)
        return JSONResponse(envelope, headers={"Cache-Control": "no-store"}) if envelope else _erro(409, "publicação indisponível")


@router.get("/preparos/{chave}/{versao}/pacote")
def pacote_do_preparo(chave: str, versao: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                     fabrica: Any = Depends(get_session_factory)) -> Any:
    with fabrica() as db:
        pacote = _pacote_do_preparo(db, agente, chave, versao)
        if pacote is None:
            return _erro(404, "versão indisponível para esta máquina")
        return _servir_pacote(db, request, agente, pacote, "agent.preparo.recusado", pacote.package_id)


def _conferir_publicacao(db: Any, pacote: Any, conteudo: Any) -> tuple[str, str] | None:
    """``None`` se a publicação do pacote passa em ``verificar_publicacao``; senão (código, detalhe)."""
    from modules.catalog.domain.publicacao import SEM_DECLARACAO, SEM_ENVELOPE
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    envelope, declaracao, sequencia = montar_publicacao(db).para_o_agent(pacote.package_id)
    if envelope is None:
        return SEM_ENVELOPE, "o pacote não tem envelope assinado"
    if declaracao is None:
        return SEM_DECLARACAO, "nenhuma declaração de chaves recebida"
    try:
        confianca.verificar_publicacao(envelope, conteudo() if callable(conteudo) else conteudo, declaracao=declaracao,
                                       raiz=confianca.carregar_raiz(), agora=datetime.now(UTC), sequencia_vista=sequencia)
    except confianca.PublicacaoRecusada as exc:
        return exc.codigo.value, exc.detalhe
    return None


@router.get("/attempts/{attempt_id}/package/manifesto")
def manifesto_do_pacote(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                        fabrica: Any = Depends(get_session_factory)) -> Any:
    """O envelope assinado do pacote da tentativa (as mesmas regras do pacote: desta sessão, desde a oferta)."""
    from modules.catalog.domain.publicacao import SEM_ENVELOPE
    from modules.catalog.infrastructure.publicacao import montar_publicacao

    with fabrica() as db:
        try:
            pacote = PacoteDaTentativaDoAgent(SqlAlchemyAgentAttemptReader(db)).execute(
                attempt_id=attempt_id, agent_id=agente.agent_id, agent_instance_id=agente.agent_instance_id)
        except TentativaRecusada as exc:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id, motivo=exc.motivo)
            return _recusa(exc)
        envelope, _, _ = montar_publicacao(db).para_o_agent(pacote.package_id)
        if envelope is None:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id,
                           motivo=f"pacote {pacote.package_id} sem envelope assinado")
            return JSONResponse(status_code=409, content={"erro": "pacote sem publicação assinada", "codigo": SEM_ENVELOPE})
    return JSONResponse(content=envelope)


@router.get("/attempts/{attempt_id}/pasta/manifesto")
def manifesto_da_pasta(attempt_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                       fabrica: Any = Depends(get_session_factory)) -> Any:
    """Pasta local assinada (Fase 5c): o envelope da versão da tentativa (tipo ``pasta``), com as regras da tentativa.
    O Agent confere a cadeia e, na pasta da máquina, cada arquivo antes de rodar."""
    from sqlalchemy import text

    from modules.catalog.domain.publicacao import SEM_ENVELOPE
    from modules.catalog.infrastructure.publicacao import montar_publicacao
    from modules.dispatch.application.use_cases.entrega_agent import ESTADOS_DO_PACOTE, conferir_tentativa

    with fabrica() as db:
        try:
            tentativa = conferir_tentativa(SqlAlchemyAgentAttemptReader(db).tentativa(attempt_id), agent_id=agente.agent_id,
                                           agent_instance_id=agente.agent_instance_id, estados=ESTADOS_DO_PACOTE)
        except TentativaRecusada as exc:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id, motivo=exc.motivo)
            return _recusa(exc)
        versao = db.execute(text("SELECT automation_version_id FROM task_executions WHERE id = :t"),
                            {"t": tentativa.task_execution_id}).scalar()
        envelope = montar_publicacao(db).envelope_da_pasta(int(versao)) if versao is not None else None
        if envelope is None:
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id,
                           motivo="versão da tentativa sem pasta assinada")
            return JSONResponse(status_code=409, content={"erro": "pasta sem publicação assinada", "codigo": SEM_ENVELOPE})
    return JSONResponse(content=envelope)


@router.get("/confianca/declaracao")
def declaracao_vigente(agente: AgentAutenticado = Depends(agent_autenticado), fabrica: Any = Depends(get_session_factory)) -> Any:
    """A declaração de chaves vigente, como chegou (o Agent confere contra a raiz embutida nele)."""
    from fastapi.responses import Response

    from modules.catalog.infrastructure.publicacao import montar_publicacao

    with fabrica() as db:
        texto = montar_publicacao(db).declaracao_vigente()
    if texto is None:
        return _erro(404, "nenhuma declaração de chaves recebida")
    return Response(texto.encode("utf-8"), media_type="application/json")


@router.put("/uploads/{upload_session_id}")
async def receber_upload(upload_session_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                         fabrica: Any = Depends(get_session_factory)) -> Any:

    def ler_o_limite() -> int:
        with fabrica() as db:
            return ler_limite_em_bytes(db, "artifact.max_size_mb")

    limite = await run_in_threadpool(ler_o_limite)
    tipo = request.headers.get("content-type") or "application/octet-stream"
    temporario: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="agent_upload_", delete=False) as arquivo:
            temporario = Path(arquivo.name)
            tamanho = 0
            async for parte in request.stream():
                tamanho += len(parte)
                if tamanho > limite:
                    return _erro(413, "artefato grande demais")
                arquivo.write(parte)

        def guardar() -> Any:
            with fabrica() as db:
                adapters = build_storage_adapters(db)
                try:
                    artefato = StoreUploadedArtifactBytes(
                        adapters.artifacts, adapters.stored_objects, adapters.upload_sessions, adapters.object_storage,
                        adapters.transaction,
                    ).execute(StoreUploadedArtifactBytesCommand(
                        upload_session_id=upload_session_id, file_path=temporario, content_type=tipo,
                        agent_id=agente.agent_id, agent_instance_id=agente.agent_instance_id))
                except (ArtifactSecurityError, ArtifactNotFound) as exc:
                    auditar_recusa(db, request, agente, acao="agent.upload.recusado", recurso=upload_session_id, motivo=str(exc))
                    return _erro(403, "sessão de upload não pertence a esta sessão do Agent")
                except ArtifactConflict as exc:
                    auditar_recusa(db, request, agente, acao="agent.upload.recusado", recurso=upload_session_id, motivo=str(exc))
                    return _erro(409, "artefato já enviado")
                except StorageError as exc:
                    auditar_recusa(db, request, agente, acao="agent.upload.recusado", recurso=upload_session_id, motivo=str(exc))
                    return _erro(422, "sessão de upload vencida ou inválida")
            return {"artifact_id": artefato.id, "status": artefato.status, "size_bytes": artefato.size_bytes,
                    "sha256": artefato.sha256}

        return await run_in_threadpool(guardar)
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()
