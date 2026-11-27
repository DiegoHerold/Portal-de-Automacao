"""Rotas HTTPS do Agent para a tentativa (``contracts/enrollment/v1/README.md``), sempre com a sessão.

- ``GET /api/v1/agent-gateway/attempts/{id}/input``: parâmetros e itens do job, montados pela mesma
  função do modo direto (``entrada_do_job``), no formato de ``attempt-input.schema.json``. Só depois do
  commit (committed, preparing, running).
- ``GET /api/v1/agent-gateway/attempts/{id}/package``: o pacote publicado da versão. Armazenamento
  local: o Portal serve o arquivo. S3: ``302`` para uma URL do armazenamento válida por 60 s (a única
  outra origem que o Agent aceita). Desde a oferta (o Agent pode preparar antes do commit).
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
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from gateway.agent_gateway.authentication import AgentAutenticado, agent_autenticado
from gateway.agent_gateway.outbound import strict_outbound
from infrastructure.config import get_settings
from infrastructure.database import get_session_factory
from infrastructure.storage import get_package_storage
from modules.dispatch.application.use_cases.entrega_agent import (
    ESTADO,
    EntradaDaTentativa,
    PacoteDaTentativaDoAgent,
    TentativaRecusada,
)
from modules.dispatch.infrastructure.repositories.sqlalchemy_entrega_agent import SqlAlchemyAgentAttemptReader
from modules.governance.domain.audit import AuditEvent
from modules.governance.infrastructure.repositories import SqlAlchemyAuditEventRepository
from modules.governance.infrastructure.limites import ler_limite_em_bytes
from modules.shared.infrastructure.contracts import ContractViolation, validate_document
from modules.storage.application.dto import StoreUploadedArtifactBytesCommand
from modules.storage.application.use_cases import StoreUploadedArtifactBytes
from modules.storage.domain.errors import ArtifactConflict, ArtifactNotFound, ArtifactSecurityError, StorageError
from modules.storage.infrastructure.adapters import build_storage_adapters

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/agent-gateway", tags=["agent-gateway"])

ATTEMPT_INPUT = "enrollment/v1/attempt-input.schema.json"
# O 302 do S3 vale só o suficiente para o Agent começar o download.
VALIDADE_DA_URL_DO_PACOTE_S = 60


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
            resource_type="execution_attempt" if acao.startswith("agent.tentativa") else "upload_session",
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
        armazenamento = get_package_storage()
        if get_settings().storage_backend == "s3":
            url = armazenamento.get_download_url(pacote.bucket, pacote.object_key, VALIDADE_DA_URL_DO_PACOTE_S)
            return RedirectResponse(url, status_code=302)
        caminho = armazenamento.open_local_path(pacote.bucket, pacote.object_key)
        if not caminho.is_file():
            auditar_recusa(db, request, agente, acao="agent.tentativa.recusada", recurso=attempt_id,
                           motivo=f"arquivo do pacote {pacote.package_id} não está no armazenamento")
            return _erro(409, "pacote indisponível")
    cabecalhos = {"X-Content-SHA256": pacote.sha256} if pacote.sha256 else {}
    return FileResponse(caminho, media_type="application/zip", filename=f"{pacote.package_id}.zip", headers=cabecalhos)


@router.put("/uploads/{upload_session_id}")
async def receber_upload(upload_session_id: str, request: Request, agente: AgentAutenticado = Depends(agent_autenticado),
                         fabrica: Any = Depends(get_session_factory)) -> Any:
    with fabrica() as db:
        limite = ler_limite_em_bytes(db, "artifact.max_size_mb")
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
    finally:
        if temporario is not None and temporario.exists():
            temporario.unlink()
