"""Confirmar de novo, com a Microsoft, quem está agindo (27/11/2026): a publicação assinada.

O botão "Assinar e publicar" (Automações) e "Preparar declaração" (Configurações > Publicação) levam
a pessoa, já logada no Portal, ao login Microsoft do registro de aplicativo "Publicação", sempre com a
senha e o MFA de novo (``prompt=login``). Na volta, além do fluxo (state, vínculo com o navegador,
PKCE, nonce, 10 min, uso único — o mesmo mecanismo do login, ``FluxosMicrosoft``), confere:

- o locatário (``tid``) é o do Portal;
- a conta (``oid``) é a do publicador configurado (``PUBLICACAO_OID_DO_PUBLICADOR``); outra conta,
  mesmo da Biason, é recusada (``conta_errada``);
- quem começou continua ativa no Portal.

Aceito, devolve a identidade e o access token do Key Vault, que só vive na memória da requisição do
retorno: quem chamou usa e descarta. Recusas com motivo fixo na auditoria (``publicacao.login_recusado``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Callable
from uuid import uuid4

from modules.access.application.login_microsoft import (
    CONTA_INATIVA,
    ESTADO_INVALIDO,
    PROVEDOR_INDISPONIVEL,
    TENANT_ERRADO,
    FluxosMicrosoft,
    IdentidadeMicrosoft,
    Inicio,
    ProvedorIndisponivel,
    ProvedorOidc,
    pessoa_ativa,
)
from modules.governance.domain.audit import AuditEvent

PUBLICAR = "publicar"    # assinar uma versão (referência: o pedido de assinatura)
DECLARAR = "declarar"    # ler as chaves do Key Vault para o pedido de declaração
FINALIDADES = (PUBLICAR, DECLARAR)
CONTA_ERRADA = "conta_errada"

_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


@dataclass(frozen=True)
class Reautenticacao:
    """O resultado da volta. ``motivo`` preenchido: recusada (sem identidade nem token)."""

    finalidade: str
    user_id: int | None
    referencia: str | None
    motivo: str | None = None
    identidade: IdentidadeMicrosoft | None = None
    token: str | None = field(default=None, repr=False)

    @property
    def aceita(self) -> bool:
        return self.motivo is None


class ReautenticacaoMicrosoft:
    def __init__(self, repo: Any, provedor: ProvedorOidc, auditoria: Any, chave: str, tenant_id: str, redirect_uri: str,
                 oid_exigido: str, agora: Callable[[], datetime] | None = None) -> None:
        self.repo = repo
        self.provedor = provedor
        self.auditoria = auditoria
        self.tenant_id = tenant_id.strip().lower()
        self.redirect_uri = redirect_uri
        self.oid_exigido = oid_exigido.strip().lower()
        self._agora = agora or (lambda: datetime.now(UTC))
        self.fluxos = FluxosMicrosoft(repo, chave, lambda: self._agora())

    def iniciar(self, finalidade: str, user_id: int, referencia: str | None = None, ip: str | None = None,
                user_agent: str | None = None) -> Inicio:
        """URL do login Microsoft (com ``prompt=login``) e o vínculo para o cookie. A pessoa já está
        logada no Portal: o fluxo fica preso a ela."""
        if finalidade not in FINALIDADES:
            raise ValueError("finalidade desconhecida")
        try:
            return self.fluxos.abrir(self.provedor, self.redirect_uri, finalidade=finalidade, user_id=user_id, destino=None,
                                     ip=ip, referencia=referencia)
        except ProvedorIndisponivel:
            self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, referencia, ip, user_agent, {"etapa": "inicio"})
            raise

    def retorno(self, resposta: dict[str, str], vinculo: str | None, ip: str | None = None,
                user_agent: str | None = None) -> Reautenticacao:
        volta = self.fluxos.fechar(resposta, vinculo)
        finalidade = volta.finalidade if volta.finalidade in FINALIDADES else PUBLICAR
        user_id, referencia = volta.user_id, volta.referencia
        if not volta.valido or volta.finalidade not in FINALIDADES:
            return self._recusa(finalidade, ESTADO_INVALIDO, user_id, referencia, ip, user_agent, {})
        try:
            acesso = self.provedor.concluir_com_token(self.redirect_uri, volta.state, volta.nonce, volta.code_verifier, resposta)
        except ProvedorIndisponivel:
            return self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, referencia, ip, user_agent, {"etapa": "retorno"})
        identidade = acesso.identidade
        quem = {"microsoft_email": identidade.email, "oid": identidade.object_id}
        if str(identidade.tenant_id or "").strip().lower() != self.tenant_id:
            return self._recusa(finalidade, TENANT_ERRADO, user_id, referencia, ip, user_agent, {**quem, "tid": identidade.tenant_id})
        oid = str(identidade.object_id or "").strip().lower()
        if not _GUID.fullmatch(oid):
            return self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, referencia, ip, user_agent, {"etapa": "oid"})
        if oid != self.oid_exigido:
            return self._recusa(finalidade, CONTA_ERRADA, user_id, referencia, ip, user_agent, quem)
        user = self.repo.usuario(user_id) if user_id is not None else None
        if not pessoa_ativa(user) or self.repo.e_tecnico(user.id):
            return self._recusa(finalidade, CONTA_INATIVA, user_id, referencia, ip, user_agent, quem)
        identidade = IdentidadeMicrosoft(tenant_id=self.tenant_id, object_id=oid, nome=identidade.nome, email=identidade.email)
        return Reautenticacao(finalidade, user_id, referencia, identidade=identidade, token=acesso.token)

    def _recusa(self, finalidade: str, motivo: str, user_id: int | None, referencia: str | None, ip: str | None,
                user_agent: str | None, dados: dict[str, Any]) -> Reautenticacao:
        metadados = {"motivo": motivo, "finalidade": finalidade, "referencia": referencia, **dados}
        self.auditoria.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(user_id) if user_id is not None else None,
            action="publicacao.login_recusado", resource_type="user",
            resource_id=str(user_id) if user_id is not None else "desconhecido",
            metadata={k: v for k, v in metadados.items() if v is not None}, ip=ip, user_agent=user_agent,
            occurred_at=self._agora()))
        return Reautenticacao(finalidade, user_id, referencia, motivo=motivo)
