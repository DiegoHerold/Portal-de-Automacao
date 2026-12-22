from __future__ import annotations

from typing import Any

from fastapi import Depends, status
from sqlalchemy.orm import Session

from api.errors import http_error
from infrastructure.database import get_db
from modules.access.application.use_cases import PermissionChecker
from modules.access.domain import AccessResourceNotFound, AuthorizationDenied
from modules.access.infrastructure.adapters import build_access_adapters


def ensure_automation_action(db: Session, user: Any, automation_id: int, action: str) -> int:
    try:
        return automacao_permite(db, user, automation_id, action)
    except AccessResourceNotFound as exc:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", str(exc)) from exc
    except AuthorizationDenied as exc:
        raise http_error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", str(exc)) from exc


# Ação antiga da categoria -> concessão na automação que também a dá (ADR-096).
_PELA_CONCESSAO = {"can_view": "ver_execucoes", "can_execute": "executar"}


def automacao_permite(db: Session, user: Any, automation_id: int, action: str) -> int:
    """Ver e executar uma automação: pelos times (categoria) ou por uma concessão na própria automação
    (Acessos; direto ou pelo time). As outras ações seguem só a categoria. Devolve a categoria."""
    checker = PermissionChecker(build_access_adapters(db).access)
    try:
        return checker.ensure_automation_action(user, automation_id, action)
    except AuthorizationDenied:
        concessao = _PELA_CONCESSAO.get(action)
        if concessao is None or not acesso_por_automacao(db).pode(user, automation_id, concessao):
            raise
        return int(build_access_adapters(db).access.get_automation_category_id(automation_id))


def tem_alguma(db: Session, user: Any, *chaves: str) -> bool:
    """O papel da pessoa inclui alguma destas funcionalidades? Admin tem todas."""
    access = build_access_adapters(db).access
    checker = PermissionChecker(access)
    if any(checker.has_permission(user, chave) for chave in chaves):
        return True
    # Usuário montado só com o nome do papel (sem role_id): as funcionalidades vêm do papel pelo nome.
    papel = getattr(user, "role", None)
    slug = getattr(papel, "slug", papel)
    if getattr(user, "role_id", None) is None and getattr(papel, "id", None) is None and isinstance(slug, str):
        registro = access.get_role_by_slug(slug)
        if registro is not None and set(chaves) & set(access.list_permissions_for_role(registro.id)):
            return True
    return False


def precisa(*chaves: str) -> Any:
    """Dependência de rota: o papel da pessoa inclui alguma destas funcionalidades
    (``historico.ver``, ``usuarios.gerenciar``...). Admin passa sempre."""
    from modules.access.api.dependencies import get_current_user

    def _conferir(db: Session = Depends(get_db), user: Any = Depends(get_current_user)) -> None:
        if not tem_alguma(db, user, *chaves):
            raise http_error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", "O seu papel não inclui esta área do Portal.")

    return _conferir


DETALHES_TECNICOS = "detalhes_tecnicos.ver"


def visao_tecnica(db: Session, user: Any) -> bool:
    """ADR-082: quem tem "Detalhes técnicos" vê máquinas, versões, repositórios, requisitos e o rastro do
    despacho. Sem ela (o Operator, por padrão), as respostas da API saem sem isso."""
    return tem_alguma(db, user, DETALHES_TECNICOS)


def exige_visao_tecnica() -> Any:
    """Dependência de rota para o que só existe na visão técnica (abas Técnico, Requisitos, Dados...)."""
    return precisa(DETALHES_TECNICOS)


def sem_chaves(dado: Any, chaves: frozenset[str] | set[str]) -> Any:
    """Cópia do dado sem as chaves pedidas, em qualquer nível (dicionários e listas)."""
    if isinstance(dado, dict):
        return {k: sem_chaves(v, chaves) for k, v in dado.items() if k not in chaves}
    if isinstance(dado, list):
        return [sem_chaves(v, chaves) for v in dado]
    return dado


def acesso_por_automacao(db: Session) -> Any:
    from modules.access.application.concessoes import AcessoPorAutomacao
    from modules.access.infrastructure.repositories.sqlalchemy_grants import SqlAlchemyGrantRepository

    return AcessoPorAutomacao(build_access_adapters(db).access, SqlAlchemyGrantRepository(db))


def ensure_automation_grant(db: Session, user: Any, automation_id: int | None, acao: str) -> None:
    """Concessão por automação (Fase 4): ``ver_execucoes``, ``ver_telas_e_logs``, ``executar``..."""
    try:
        acesso_por_automacao(db).garantir(user, automation_id, acao)
    except AccessResourceNotFound as exc:
        raise http_error(status.HTTP_404_NOT_FOUND, "NOT_FOUND", str(exc)) from exc
    except AuthorizationDenied as exc:
        raise http_error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", str(exc)) from exc


def ensure_permission(db: Session, user: Any, permission: str) -> None:
    try:
        PermissionChecker(build_access_adapters(db).access).ensure_permission(user, permission)
    except AuthorizationDenied as exc:
        raise http_error(status.HTTP_403_FORBIDDEN, "PERMISSION_DENIED", str(exc)) from exc
