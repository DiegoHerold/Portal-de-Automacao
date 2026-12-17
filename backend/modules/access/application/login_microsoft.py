"""Login com conta Microsoft (Entra ID), 27/11/2026, no modelo do guia de SSO do Biason Monitor.

- Authorization Code + PKCE no servidor (o provedor real usa MSAL), um locatário só.
- A pessoa só entra se a conta Microsoft estiver **ligada** a ela, pelo par (tid, oid) do Entra.
  Desde 30/11/2026 o primeiro login liga sozinho (``MICROSOFT_LIGAR_PELO_EMAIL``, ligado por
  padrão): o nome de login do Entra (UPN, ``preferred_username``, que só o administrador do
  locatário muda e fica num domínio verificado) igual ao e-mail de **uma só** pessoa ativa do Portal
  ainda sem conta Microsoft. O claim ``email`` não serve para isso (pode não ser verificado). Fora
  disso, a própria pessoa liga, já logada (Configurações); quem gerencia os usuários pode desligar.
- Os tokens da Microsoft nunca saem do servidor nem vão a log: do retorno só ficam tid, oid, nome
  e e-mail. A sessão é a mesma do login por senha (``Acesso.abrir_sessao``), sem o código por
  e-mail: o MFA é o da Microsoft.
- Caminho: ``iniciar`` guarda o fluxo (state, nonce, verificador PKCE; 10 min, uso único), ligado a
  um cookie do navegador que começou; ``retorno`` confere tudo e, no login, gera um código de troca
  (60 s, uso único, só o HMAC guardado) que a tela troca pela sessão em ``trocar``.
- Recusa sempre com motivo fixo na auditoria (``login_microsoft_recusado``).
- O login por e-mail e senha continua sempre (contingência).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Callable, Protocol
from uuid import uuid4

from modules.access.domain.funcionalidades import FUNCIONALIDADES
from modules.governance.domain.audit import AuditEvent

FLUXO = timedelta(minutes=10)
TROCA = timedelta(seconds=60)
APAGAR_DEPOIS_DE = timedelta(hours=1)

# Motivos fixos (decisão de 27/11/2026). "Ligar a conta" tem mais dois.
SEM_VINCULO = "sem_vinculo"
CONTA_INATIVA = "conta_inativa"
TENANT_ERRADO = "tenant_errado"
ESTADO_INVALIDO = "estado_invalido"
PROVEDOR_INDISPONIVEL = "provedor_indisponivel"
JA_LIGADA_A_OUTRA_PESSOA = "ja_ligada_a_outra_pessoa"
CONTA_JA_LIGADA = "conta_ja_ligada"

_GUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


# -- porta do provedor (OIDC) ---------------------------------------------------------------------
@dataclass(frozen=True)
class PedidoAoProvedor:
    """O que vai para a Microsoft e o que precisa voltar com ela (nonce e verificador PKCE)."""

    url: str
    nonce: str
    code_verifier: str


@dataclass(frozen=True)
class IdentidadeMicrosoft:
    tenant_id: str
    object_id: str
    nome: str | None = None
    email: str | None = None
    upn: str | None = None  # preferred_username: o nome de login do Entra (liga sozinho no 1º login)


@dataclass(frozen=True)
class AcessoDelegado:
    """Identidade e o access token delegado (o do Key Vault, na publicação). O token só vive na
    memória da requisição de quem pediu e nunca aparece no ``repr``."""

    identidade: IdentidadeMicrosoft
    token: str = field(repr=False)


class ProvedorIndisponivel(Exception):
    """A Microsoft não respondeu, recusou ou devolveu algo inválido. A mensagem nunca leva token."""


class ProvedorOidc(Protocol):
    def iniciar(self, redirect_uri: str, state: str, escolher_conta: bool = False) -> PedidoAoProvedor:
        raise NotImplementedError

    def concluir(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                 resposta: dict[str, str]) -> IdentidadeMicrosoft:
        """Troca o código (com o verificador PKCE) e confere o nonce. Levanta ``ProvedorIndisponivel``."""
        raise NotImplementedError

    def concluir_com_token(self, redirect_uri: str, state: str, nonce: str, code_verifier: str,
                           resposta: dict[str, str]) -> AcessoDelegado:
        """Como ``concluir``, devolvendo também o access token (só a publicação usa)."""
        raise NotImplementedError


# -- erros e resultados ---------------------------------------------------------------------------
class DestinoInvalido(ValueError):
    pass


class TrocaInvalida(Exception):
    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class JaLigada(Exception):
    pass


class NaoPodeLigar(Exception):
    pass


@dataclass(frozen=True)
class Inicio:
    url: str
    vinculo: str  # vai no cookie do navegador; só o HMAC fica no banco


@dataclass(frozen=True)
class FluxoDeVolta:
    """O fluxo achado pelo ``state`` ao voltar da Microsoft, já gasto. ``valido``: existia, não tinha
    vencido nem sido usado, voltou ao navegador que começou (o cookie) e ainda tinha nonce e verificador."""

    valido: bool
    state: str
    finalidade: str | None = None
    user_id: int | None = None
    destino: str | None = None
    referencia: str | None = None
    nonce: str | None = field(default=None, repr=False)
    code_verifier: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Retorno:
    finalidade: str  # "entrar" ou "ligar"
    codigo: str | None = None  # login aceito: o código de troca (60 s)
    motivo: str | None = None  # recusado


# -- destino depois de entrar: só telas do Portal --------------------------------------------------
_RAIZES_EXTRAS = {"settings", "pendencias", "execucoes", "jobs", "dispatch", "triggers", "governance"}
RAIZES_DO_PORTAL = frozenset({f.href.strip("/").split("/")[0] for f in FUNCIONALIDADES if f.href} | _RAIZES_EXTRAS)
_DESTINO = re.compile(r"/[A-Za-z0-9/_-]*(\?[A-Za-z0-9_.~%&=+,:-]*)?(#[A-Za-z0-9_-]*)?")


def destino_interno(valor: Any) -> str | None:
    """Caminho de uma tela do Portal (``/settings#conta``, ``/historico?pagina=2``) ou ``None``.
    URL externa, ``//host``, barra invertida ou tela que o Portal não tem: ``DestinoInvalido``."""
    if valor is None or str(valor).strip() == "":
        return None
    texto = str(valor).strip()
    if len(texto) > 500 or not _DESTINO.fullmatch(texto) or texto.startswith("//"):
        raise DestinoInvalido("destino fora do Portal")
    raiz = texto.split("?", 1)[0].split("#", 1)[0].strip("/").split("/", 1)[0]
    if raiz not in RAIZES_DO_PORTAL:
        raise DestinoInvalido("destino fora do Portal")
    return texto


# -- limite por origem ----------------------------------------------------------------------------
class LimitePorOrigem:
    """Janela deslizante por chave (rota + IP), na memória do processo. Defesa extra: os códigos
    já são aleatórios de 256 bits e valem uma vez."""

    MAXIMO_DE_CHAVES = 10_000

    def __init__(self, maximo: int, janela_s: float, relogio: Callable[[], float] = time.monotonic) -> None:
        self.maximo = maximo
        self.janela_s = janela_s
        self._relogio = relogio
        self._vezes: dict[str, deque[float]] = {}
        self._trava = threading.Lock()

    def permitir(self, chave: str) -> bool:
        agora = self._relogio()
        with self._trava:
            vezes = self._vezes.get(chave)
            if vezes is None:
                if len(self._vezes) >= self.MAXIMO_DE_CHAVES:
                    self._limpar(agora)
                vezes = self._vezes[chave] = deque()
            while vezes and vezes[0] <= agora - self.janela_s:
                vezes.popleft()
            if len(vezes) >= self.maximo:
                return False
            vezes.append(agora)
            return True

    def esquecer(self) -> None:
        with self._trava:
            self._vezes.clear()

    def _limpar(self, agora: float) -> None:
        for chave in [c for c, v in self._vezes.items() if not v or v[-1] <= agora - self.janela_s]:
            del self._vezes[chave]
        if len(self._vezes) >= self.MAXIMO_DE_CHAVES:  # ainda cheio: some com os mais antigos
            for chave in sorted(self._vezes, key=lambda c: self._vezes[c][-1])[: len(self._vezes) // 2]:
                del self._vezes[chave]


# -- ida e volta à Microsoft (login e publicação) ----------------------------------------------------
class FluxosMicrosoft:
    """O caminho de ida e volta à Microsoft, o mesmo para o login e para a publicação assinada:
    ``state`` aleatório (só o HMAC no banco), vínculo com o navegador que começou (cookie; só o HMAC),
    nonce e verificador PKCE guardados no servidor e apagados ao voltar; 10 minutos e uso único."""

    def __init__(self, repo: Any, chave: str, agora: Callable[[], datetime]) -> None:
        self.repo = repo
        self._chave = chave.encode("utf-8")
        self._agora = agora

    def hash(self, tipo: str, valor: str) -> str:
        return hmac.new(self._chave, f"microsoft:{tipo}:{valor}".encode("utf-8"), hashlib.sha256).hexdigest()

    def abrir(self, provedor: ProvedorOidc, redirect_uri: str, *, finalidade: str, user_id: int | None,
              destino: str | None, ip: str | None, referencia: str | None = None, escolher_conta: bool = False) -> Inicio:
        """Pede a URL à Microsoft e guarda o fluxo. ``ProvedorIndisponivel`` sobe para quem chamou auditar."""
        agora = self._agora()
        self.repo.apagar_vencidos(agora - APAGAR_DEPOIS_DE)
        state = secrets.token_urlsafe(32)
        pedido = provedor.iniciar(redirect_uri, state, escolher_conta=escolher_conta)
        vinculo = secrets.token_urlsafe(32)
        extra = {"referencia": referencia} if referencia is not None else {}
        self.repo.criar_fluxo(state_hash=self.hash("state", state), vinculo_hash=self.hash("vinculo", vinculo),
                              nonce=pedido.nonce, code_verifier=pedido.code_verifier, finalidade=finalidade, user_id=user_id,
                              destino=destino, agora=agora, expira_em=agora + FLUXO, ip=ip, **extra)
        return Inicio(url=pedido.url, vinculo=vinculo)

    def fechar(self, resposta: dict[str, str], vinculo: str | None) -> FluxoDeVolta:
        """Acha o fluxo pelo ``state`` e o gasta (uma vez só, mesmo recusado: o nonce e o verificador
        saem do banco). Nunca levanta por causa do navegador."""
        agora = self._agora()
        state = str(resposta.get("state") or "")
        fluxo = self.repo.fluxo_por_state(self.hash("state", state), travar=True) if state else None
        if fluxo is None:
            return FluxoDeVolta(False, state)
        valido = (fluxo.usado_em is None and fluxo.expira_em > agora and bool(vinculo)
                  and hmac.compare_digest(fluxo.vinculo_hash, self.hash("vinculo", str(vinculo))))
        nonce, verificador = fluxo.nonce, fluxo.code_verifier
        if fluxo.usado_em is None:
            self.repo.usar_fluxo(fluxo, agora)
        return FluxoDeVolta(valido=valido and bool(nonce) and bool(verificador), state=state, finalidade=fluxo.finalidade,
                            user_id=fluxo.user_id, destino=fluxo.destino, referencia=getattr(fluxo, "referencia", None),
                            nonce=nonce, code_verifier=verificador)


# -- caso de uso ----------------------------------------------------------------------------------
def pessoa_ativa(user: Any) -> bool:
    return bool(user is not None and user.is_active and (getattr(user, "status", None) or "active") == "active")


class LoginMicrosoft:
    def __init__(self, repo: Any, provedor: ProvedorOidc, acesso: Any, auditoria: Any, chave: str, tenant_id: str,
                 redirect_uri: str, agora: Callable[[], datetime] | None = None, ligar_pelo_email: bool = True) -> None:
        self.repo = repo
        self.provedor = provedor
        self.acesso = acesso  # Acesso: abre a mesma sessão do login por senha
        self.auditoria = auditoria
        self.tenant_id = tenant_id.strip().lower()
        self.redirect_uri = redirect_uri
        self.ligar_pelo_email = ligar_pelo_email
        self._agora = agora or (lambda: datetime.now(UTC))
        self.fluxos = FluxosMicrosoft(repo, chave, lambda: self._agora())

    def _hash(self, tipo: str, valor: str) -> str:
        return self.fluxos.hash(tipo, valor)

    # -- começar --------------------------------------------------------------------------------
    def iniciar(self, destino: Any = None, ip: str | None = None, user_agent: str | None = None) -> Inicio:
        """Login: o destino (tela do Portal) volta junto com a sessão."""
        return self._iniciar("entrar", None, destino_interno(destino), ip, user_agent)

    def iniciar_ligacao(self, user_id: int, ip: str | None = None, user_agent: str | None = None) -> Inicio:
        """Ligar a conta Microsoft à pessoa logada. Já ligada: ``JaLigada`` (desligar é em Usuários)."""
        user = self.repo.usuario(user_id)
        if not pessoa_ativa(user) or self.repo.e_tecnico(user_id):
            raise NaoPodeLigar("Esta conta não pode ligar uma conta Microsoft.")
        if user.microsoft_object_id:
            raise JaLigada("Sua conta já está ligada a uma conta Microsoft. Para trocar, peça a quem gerencia os usuários para desligar.")
        return self._iniciar("ligar", user_id, None, ip, user_agent)

    def _iniciar(self, finalidade: str, user_id: int | None, destino: str | None, ip: str | None,
                 user_agent: str | None) -> Inicio:
        try:
            return self.fluxos.abrir(self.provedor, self.redirect_uri, finalidade=finalidade, user_id=user_id,
                                     destino=destino, ip=ip, escolher_conta=finalidade == "ligar")
        except ProvedorIndisponivel:
            self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, ip, user_agent, {"etapa": "inicio"})
            raise

    # -- voltar da Microsoft --------------------------------------------------------------------
    def retorno(self, resposta: dict[str, str], vinculo: str | None, ip: str | None = None,
                user_agent: str | None = None) -> Retorno:
        """Confere o fluxo (existe, não venceu, não foi usado, mesmo navegador) e a identidade.
        Nunca levanta por causa do navegador: devolve o motivo para a tela."""
        agora = self._agora()
        volta = self.fluxos.fechar(resposta, vinculo)  # uma vez só, mesmo recusado
        # Um fluxo da publicação que voltou por aqui não vale (e o motivo vai como login).
        finalidade = volta.finalidade if volta.finalidade in ("entrar", "ligar") else "entrar"
        user_id = volta.user_id
        if not volta.valido or volta.finalidade != finalidade:
            return self._recusa(finalidade, ESTADO_INVALIDO, user_id, ip, user_agent, {})
        try:
            identidade = self.provedor.concluir(self.redirect_uri, volta.state, volta.nonce, volta.code_verifier, resposta)
        except ProvedorIndisponivel:
            return self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, ip, user_agent, {"etapa": "retorno"})
        quem = {"microsoft_email": identidade.email, "oid": identidade.object_id}
        if str(identidade.tenant_id or "").strip().lower() != self.tenant_id:
            return self._recusa(finalidade, TENANT_ERRADO, user_id, ip, user_agent, {**quem, "tid": identidade.tenant_id})
        if not _GUID.fullmatch(str(identidade.object_id or "")):
            return self._recusa(finalidade, PROVEDOR_INDISPONIVEL, user_id, ip, user_agent, {"etapa": "oid"})
        tid, oid = self.tenant_id, identidade.object_id.lower()
        if finalidade == "ligar":
            return self._ligar(user_id, tid, oid, quem, ip, user_agent)
        user = self.repo.usuario_por_microsoft(tid, oid)
        if user is None and self.ligar_pelo_email:
            user = self._ligar_pelo_upn(tid, oid, identidade.upn, quem, ip, user_agent)
        if user is None:
            return self._recusa(finalidade, SEM_VINCULO, None, ip, user_agent, quem)
        if not pessoa_ativa(user) or self.repo.e_tecnico(user.id):
            return self._recusa(finalidade, CONTA_INATIVA, user.id, ip, user_agent, quem)
        codigo = secrets.token_urlsafe(32)
        self.repo.criar_troca(hash=self._hash("troca", codigo), user_id=user.id, destino=volta.destino, agora=agora,
                              expira_em=agora + TROCA, ip=ip)
        return Retorno("entrar", codigo=codigo)

    def _ligar(self, user_id: int | None, tid: str, oid: str, quem: dict[str, Any], ip: str | None,
               user_agent: str | None) -> Retorno:
        user = self.repo.usuario(user_id) if user_id is not None else None
        if not pessoa_ativa(user):
            return self._recusa("ligar", CONTA_INATIVA, user_id, ip, user_agent, quem)
        dono = self.repo.usuario_por_microsoft(tid, oid)
        if dono is not None and dono.id != user.id:
            return self._recusa("ligar", JA_LIGADA_A_OUTRA_PESSOA, user.id, ip, user_agent, {**quem, "ligada_a": dono.id})
        if user.microsoft_object_id and (user.microsoft_tenant_id, user.microsoft_object_id) != (tid, oid):
            return self._recusa("ligar", CONTA_JA_LIGADA, user.id, ip, user_agent, quem)
        if not self.repo.ligar(user, tid, oid, self._agora()):  # outra pessoa ligou o mesmo par ao mesmo tempo
            return self._recusa("ligar", JA_LIGADA_A_OUTRA_PESSOA, user.id, ip, user_agent, quem)
        self._auditar("conta_microsoft.ligada", user.id, user.id, ip, user_agent, {**quem, "tid": tid})
        return Retorno("ligar")

    def _ligar_pelo_upn(self, tid: str, oid: str, upn: str | None, quem: dict[str, Any], ip: str | None,
                        user_agent: str | None) -> Any:
        """Primeiro login: liga sozinho se o UPN for o e-mail de uma só pessoa ativa, sem conta
        Microsoft e que não é conta técnica. Qualquer dúvida: ``None`` (vira ``sem_vinculo``)."""
        upn = str(upn or "").strip().lower()
        if "@" not in upn:
            return None
        candidatas = [u for u in self.repo.usuarios_por_email(upn) if pessoa_ativa(u)]
        if len(candidatas) != 1:
            return None
        user = candidatas[0]
        if user.microsoft_object_id or self.repo.e_tecnico(user.id):
            return None
        if not self.repo.ligar(user, tid, oid, self._agora()):  # outra pessoa ligou o mesmo par ao mesmo tempo
            return None
        self._auditar("conta_microsoft.ligada", user.id, user.id, ip, user_agent,
                      {**quem, "tid": tid, "upn": upn, "automatica": True})
        return user

    # -- trocar o código pela sessão -------------------------------------------------------------
    def trocar(self, codigo: str, ip: str | None = None, user_agent: str | None = None) -> dict[str, Any]:
        agora = self._agora()
        troca = self.repo.troca_por_hash(self._hash("troca", str(codigo or "")), travar=True) if codigo else None
        if troca is None or troca.usado_em is not None or troca.expira_em <= agora:
            if troca is not None and troca.usado_em is None:
                self.repo.usar_troca(troca, agora)
            self._recusa("entrar", ESTADO_INVALIDO, troca.user_id if troca else None, ip, user_agent, {"etapa": "troca"})
            raise TrocaInvalida(ESTADO_INVALIDO)
        self.repo.usar_troca(troca, agora)
        user = self.repo.usuario(troca.user_id)
        # Nos 60 s entre o retorno e a troca a conta pode ter sido desligada ou desativada.
        if user is None or not user.microsoft_object_id:
            self._recusa("entrar", SEM_VINCULO, troca.user_id, ip, user_agent, {"etapa": "troca"})
            raise TrocaInvalida(SEM_VINCULO)
        if not pessoa_ativa(user) or self.repo.e_tecnico(user.id):
            self._recusa("entrar", CONTA_INATIVA, user.id, ip, user_agent, {"etapa": "troca"})
            raise TrocaInvalida(CONTA_INATIVA)
        sessao = self.acesso.abrir_sessao(user, ip, user_agent, {"via": "microsoft"})
        return {**sessao, "destino": troca.destino}

    # -- a janela da máquina (Fase 5c) ----------------------------------------------------------
    def entrar_pela_janela(self, identidade: IdentidadeMicrosoft, janela: str, ip: str | None = None,
                           user_agent: str | None = None) -> dict[str, Any]:
        """A janela do Portal Biason entrou na Microsoft (conta do Windows ou navegador) e trouxe a identidade já
        conferida. A mesma regra do login web (locatário, a conta ligada à pessoa, pessoa ativa); a sessão sai só
        daquela máquina. Recusa com ``TrocaInvalida`` (o motivo é o mesmo da tela de login)."""
        quem = {"microsoft_email": identidade.email, "oid": identidade.object_id, "via": "janela", "janela": janela}
        if str(identidade.tenant_id or "").strip().lower() != self.tenant_id:
            self._recusa("entrar", TENANT_ERRADO, None, ip, user_agent, {**quem, "tid": identidade.tenant_id})
            raise TrocaInvalida(TENANT_ERRADO)
        if not _GUID.fullmatch(str(identidade.object_id or "")):
            self._recusa("entrar", PROVEDOR_INDISPONIVEL, None, ip, user_agent, {**quem, "etapa": "oid"})
            raise TrocaInvalida(PROVEDOR_INDISPONIVEL)
        tid, oid = self.tenant_id, identidade.object_id.lower()
        user = self.repo.usuario_por_microsoft(tid, oid)
        if user is None and self.ligar_pelo_email:
            user = self._ligar_pelo_upn(tid, oid, identidade.upn, quem, ip, user_agent)
        if user is None:
            self._recusa("entrar", SEM_VINCULO, None, ip, user_agent, quem)
            raise TrocaInvalida(SEM_VINCULO)
        if not pessoa_ativa(user) or self.repo.e_tecnico(user.id):
            self._recusa("entrar", CONTA_INATIVA, user.id, ip, user_agent, quem)
            raise TrocaInvalida(CONTA_INATIVA)
        return self.acesso.abrir_sessao(user, ip, user_agent, {"via": "microsoft_janela"}, janela=janela)

    # -- a conta da pessoa e desligar ------------------------------------------------------------
    def conta(self, user_id: int) -> dict[str, Any]:
        user = self.repo.usuario(user_id)
        ligada = bool(user is not None and user.microsoft_object_id)
        return {"ligada": ligada, "desde": user.microsoft_ligado_em if ligada else None}

    def desligar(self, user_id: int, por: int | None, ip: str | None = None, user_agent: str | None = None) -> bool:
        """Quem gerencia os usuários tira o vínculo: o próximo login Microsoft da pessoa é recusado
        (sem_vinculo) e um código de troca pendente deixa de valer."""
        user = self.repo.usuario(user_id)
        if user is None:
            raise LookupError("Usuário não encontrado.")
        if not user.microsoft_object_id:
            return False
        antes = {"tid": user.microsoft_tenant_id, "oid": user.microsoft_object_id}
        self.repo.desligar(user)
        self.repo.invalidar_trocas(user.id, self._agora())
        self._auditar("conta_microsoft.desligada", por, user.id, ip, user_agent, antes)
        return True

    # -- apoio ------------------------------------------------------------------------------------
    def _recusa(self, finalidade: str, motivo: str, user_id: int | None, ip: str | None, user_agent: str | None,
                dados: dict[str, Any]) -> Retorno:
        acao = "conta_microsoft.ligacao_recusada" if finalidade == "ligar" else "login_microsoft_recusado"
        self._auditar(acao, user_id if finalidade == "ligar" else None, user_id, ip, user_agent, {"motivo": motivo, **dados})
        return Retorno(finalidade, motivo=motivo)

    def _auditar(self, acao: str, ator: int | None, user_id: int | None, ip: str | None, user_agent: str | None,
                 dados: dict[str, Any]) -> None:
        recurso = str(user_id) if user_id is not None else "desconhecido"
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(ator) if ator is not None else None,
                                         action=acao, resource_type="user", resource_id=recurso,
                                         metadata={k: v for k, v in dados.items() if v is not None}, ip=ip,
                                         user_agent=user_agent, occurred_at=self._agora()))
