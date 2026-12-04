"""Login com código por e-mail, navegador confiável, esqueci a senha, convite e trocar a senha
(13/11/2026), no modelo do Biason Comunica.

Entrar:
1. E-mail e senha. 10 senhas erradas seguidas travam a conta por 15 minutos.
2. Navegador confiável (marcado há menos de 30 dias, para esta pessoa): entra direto.
3. Senão, um código de 6 dígitos vai por e-mail (vale 10 minutos, 5 tentativas; reenviar no
   máximo 3 por minuto). O passo entre a senha e o código é um ``desafio`` de 15 minutos.
   Marcando "Confiar neste navegador", a pessoa fica logada 30 dias neste navegador (04/12/2026):
   o navegador guarda o lembrete do dispositivo e troca por uma sessão nova quando a de 60 minutos
   vence (``renovar_navegador``), sem senha nem código. "Sair" esquece o lembrete; trocar ou
   redefinir a senha corta todos.
Sem envio de e-mail ligado no Portal, ou com e-mail que não recebe (``.local``, ``.invalid``), não
há como mandar o código: entra só com a senha (fica na auditoria com o motivo).

Senha: link de uso único por e-mail, ``{frontend}/redefinir-senha#t=...`` (o token vai no
fragmento ``#``, que o navegador não manda ao servidor nem a logs): esqueci a senha (1 h) e
convite ao criar o usuário (48 h). Definir a senha pelo link ou trocar no perfil (pede a atual)
corta os navegadores confiáveis e os links pendentes. Pedir o link sempre responde igual, exista
ou não a conta. Regras: 8 a 128 caracteres, não um caractere repetido, não conter o nome do e-mail.

Tudo o que dá acesso fica guardado só como HMAC-SHA256 com a chave do Portal.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import re
import secrets
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Callable
from uuid import uuid4

from modules.access.domain import AuthenticationFailed
from modules.governance.domain.audit import AuditEvent

DESAFIO = timedelta(minutes=15)
CODIGO = timedelta(minutes=10)
TENTATIVAS_DO_CODIGO = 5
REENVIOS_POR_MINUTO = 3
DISPOSITIVO = timedelta(days=30)
JANELA_LEMBRADA = timedelta(days=30)  # a janela da máquina fica conectada (ADR-044)
REDEFINIR = timedelta(hours=1)
CONVITE = timedelta(hours=48)
FALHAS_PARA_TRAVAR = 10
TRAVA = timedelta(minutes=15)
LINKS_POR_15_MIN = 3
DOMINIOS_QUE_NAO_RECEBEM = (".local", ".invalid", ".test", ".example", ".localhost")
SENHA_INUTILIZAVEL = "!"


class CodigoInvalido(Exception):
    def __init__(self, mensagem: str, restantes: int | None = None, voltar_ao_login: bool = False) -> None:
        super().__init__(mensagem)
        self.restantes = restantes
        self.voltar_ao_login = voltar_ao_login


class LinkInvalido(Exception):
    pass


class SenhaFraca(ValueError):
    pass


def recebe_email(email: str | None) -> bool:
    texto = str(email or "").strip().lower()
    return "@" in texto and not texto.endswith(DOMINIOS_QUE_NAO_RECEBEM)


def mascarar_email(email: str) -> str:
    local, _, dominio = email.partition("@")
    visivel = local[:2] if len(local) > 3 else local[:1]
    return f"{visivel}{'•' * max(len(local) - len(visivel), 3)}@{dominio}"


def conferir_senha(senha: str, email: str) -> None:
    if not isinstance(senha, str) or not 8 <= len(senha) <= 128:
        raise SenhaFraca("A senha precisa ter de 8 a 128 caracteres.")
    if len(set(senha)) == 1:
        raise SenhaFraca("A senha não pode ser um caractere repetido.")
    nome = email.split("@", 1)[0].lower()
    if len(nome) >= 4 and nome in senha.lower():
        raise SenhaFraca("A senha não pode conter o seu nome de e-mail.")


def senha_definida(user: Any) -> bool:
    return bool(user.password_hash) and not str(user.password_hash).startswith(SENHA_INUTILIZAVEL)


class Acesso:
    def __init__(self, repo: Any, senhas: Any, jwt: Any, auditoria: Any, chave: str, frontend_url: str,
                 enviar: Callable[[str, str, str, str], bool] | None, agora: Callable[[], datetime] | None = None) -> None:
        self.repo = repo
        self.senhas = senhas
        self.jwt = jwt
        self.auditoria = auditoria
        self._chave = chave.encode("utf-8")
        self.frontend_url = frontend_url.rstrip("/")
        self.enviar = enviar  # (para, assunto, html, tipo) -> enviou? ; None: envio de e-mail desligado
        self._agora = agora or (lambda: datetime.now(UTC))

    def _hash(self, tipo: str, valor: str) -> str:
        return hmac.new(self._chave, f"{tipo}:{valor}".encode("utf-8"), hashlib.sha256).hexdigest()

    # -- entrar ---------------------------------------------------------------------------------
    def entrar(self, email: str, senha: str, dispositivo: str | None = None, ip: str | None = None,
               user_agent: str | None = None, janela: str | None = None) -> dict[str, Any]:
        """``janela``: login feito na janela da máquina; a sessão sai só daquela máquina (Fase 5c)."""
        agora = self._agora()
        normal = str(email or "").strip().lower()
        user = self.repo.usuario_por_email(normal)
        if user is not None and user.bloqueado_ate is not None and user.bloqueado_ate > agora:
            minutos = max(1, int((user.bloqueado_ate - agora).total_seconds() // 60) + 1)
            self._auditar("login_failed", user.id, ip, user_agent, {"reason": "bloqueado", "email": normal})
            raise AuthenticationFailed(f"Conta travada por excesso de tentativas. Tente de novo em {minutos} min ou use Esqueci a senha.")
        valida = False
        if user is not None and user.is_active and senha_definida(user) and not self.repo.e_tecnico(user.id):
            try:
                valida = self.senhas.verify(senha, user.password_hash)
            except ValueError:
                valida = False
        elif user is None:
            self.senhas.hash(senha or "x")  # o mesmo tempo para conta inexistente
        if not valida:
            if user is not None:
                user.falhas_login = (user.falhas_login or 0) + 1
                if user.falhas_login >= FALHAS_PARA_TRAVAR:
                    user.bloqueado_ate, user.falhas_login = agora + TRAVA, 0
                    self._auditar("conta_travada", user.id, ip, user_agent, {"minutos": int(TRAVA.total_seconds() // 60)})
                self.repo.salvar()
            self._auditar("login_failed", user.id if user else None, ip, user_agent,
                          {"reason": "invalid_password" if user else "invalid_user", "email": normal})
            raise AuthenticationFailed("E-mail ou senha não conferem.")
        user.falhas_login, user.bloqueado_ate = 0, None
        self.repo.salvar()
        if dispositivo and self._dispositivo_valido(user.id, dispositivo, agora):
            resposta = self._sessao(user, ip, user_agent, {"via": "navegador_confiavel"}, janela=janela)
            if not janela:
                resposta["lembrado"] = True  # o navegador volta a ficar logado com o lembrete que já tem
            return resposta
        if self.enviar is None or not recebe_email(user.email):
            motivo = "envio de e-mail desligado" if self.enviar is None else "o e-mail da conta não recebe mensagens"
            return self._sessao(user, ip, user_agent, {"via": "sem_codigo", "motivo": motivo}, aviso=f"Entrou sem código: {motivo}.",
                                janela=janela)
        desafio = secrets.token_urlsafe(32)
        registro = self.repo.criar(user_id=user.id, tipo="desafio", hash=self._hash("desafio", desafio), expira_em=agora + DESAFIO,
                                   agora=agora, ip=ip)
        self._novo_codigo(user, registro.id, agora, ip, user_agent)
        return {"precisa_codigo": True, "desafio": desafio, "email": mascarar_email(user.email),
                "codigo_vale_ate": agora + CODIGO, "tentativas": TENTATIVAS_DO_CODIGO}

    def _novo_codigo(self, user: Any, desafio_id: str, agora: datetime, ip: str | None = None,
                     user_agent: str | None = None) -> None:
        """Manda o código. Sem conseguir mandar, não adianta esperar por ele: levanta com o motivo."""
        self.repo.invalidar(user.id, ("codigo",), agora)  # um código só vale de cada vez
        codigo = f"{secrets.randbelow(1_000_000):06d}"
        self.repo.criar(user_id=user.id, tipo="codigo", hash=self._hash("codigo", f"{user.id}:{desafio_id}:{codigo}"),
                        expira_em=agora + CODIGO, agora=agora, dados={"desafio": desafio_id})
        enviou = self._enviar(user.email, f"{codigo} é o seu código de acesso · Portal de Automações",
                              email_do_codigo(codigo, _primeiro_nome(user.name), agora, ip, user_agent), "login")
        if not enviou:
            raise AuthenticationFailed("Não foi possível mandar o código por e-mail agora. Tente de novo em instantes.")

    def confirmar_codigo(self, desafio: str, codigo: str, confiar: bool = False, ip: str | None = None,
                         user_agent: str | None = None, janela: str | None = None) -> dict[str, Any]:
        agora = self._agora()
        registro = self.repo.por_hash("desafio", self._hash("desafio", str(desafio or "")), travar=True)
        if registro is None or registro.usado_em is not None or registro.expira_em <= agora:
            raise CodigoInvalido("O tempo para digitar o código acabou. Entre de novo.", voltar_ao_login=True)
        user = self.repo.usuario(registro.user_id)
        atual = self.repo.codigo_do_desafio(registro.id)
        if user is None or not user.is_active or atual is None or atual.expira_em <= agora:
            raise CodigoInvalido("O código venceu. Peça outro ou entre de novo.", restantes=0)
        texto = re.sub(r"\D", "", str(codigo or ""))
        if not hmac.compare_digest(atual.hash, self._hash("codigo", f"{user.id}:{registro.id}:{texto}")):
            atual.tentativas += 1
            restantes = TENTATIVAS_DO_CODIGO - atual.tentativas
            if restantes <= 0:
                self.repo.usar(atual, agora)
                self.repo.usar(registro, agora)
                self._auditar("login_failed", user.id, ip, user_agent, {"reason": "codigo_tentativas"})
                raise CodigoInvalido("As tentativas acabaram. Entre de novo.", restantes=0, voltar_ao_login=True)
            self.repo.salvar()
            raise CodigoInvalido(f"Código errado. Resta{'m' if restantes > 1 else ''} {restantes} tentativa{'s' if restantes > 1 else ''}.",
                                 restantes=restantes)
        self.repo.usar(atual, agora)
        self.repo.usar(registro, agora)
        resposta = self._sessao(user, ip, user_agent, {"via": "codigo", "confiar": bool(confiar)}, janela=janela)
        if confiar:
            dispositivo = secrets.token_urlsafe(32)
            self.repo.criar(user_id=user.id, tipo="dispositivo", hash=self._hash("dispositivo", dispositivo),
                            expira_em=agora + DISPOSITIVO, agora=agora, ip=ip, dados={"navegador": (user_agent or "")[:200]})
            resposta["dispositivo"] = dispositivo
            resposta["dispositivo_vale_ate"] = agora + DISPOSITIVO
        return resposta

    def reenviar_codigo(self, desafio: str) -> dict[str, Any]:
        agora = self._agora()
        registro = self.repo.por_hash("desafio", self._hash("desafio", str(desafio or "")), travar=True)
        if registro is None or registro.usado_em is not None or registro.expira_em <= agora:
            raise CodigoInvalido("O tempo para digitar o código acabou. Entre de novo.", voltar_ao_login=True)
        if self.repo.codigos_do_desafio_desde(registro.id, agora - timedelta(minutes=1)) >= REENVIOS_POR_MINUTO:
            raise CodigoInvalido("Espere um minuto para pedir outro código.")
        user = self.repo.usuario(registro.user_id)
        self._novo_codigo(user, registro.id, agora, registro.ip)
        return {"email": mascarar_email(user.email), "codigo_vale_ate": agora + CODIGO, "tentativas": TENTATIVAS_DO_CODIGO}

    def _dispositivo_valido(self, user_id: int, dispositivo: str, agora: datetime) -> bool:
        registro = self.repo.por_hash("dispositivo", self._hash("dispositivo", dispositivo))
        return registro is not None and registro.user_id == user_id and registro.usado_em is None and registro.expira_em > agora

    def renovar_navegador(self, dispositivo: str, ip: str | None = None, user_agent: str | None = None) -> dict[str, Any]:
        """Navegador confiável (04/12/2026): troca o lembrete do dispositivo por uma sessão nova, sem senha
        nem código, enquanto ele valer (30 dias desde que a pessoa marcou "Confiar")."""
        agora = self._agora()
        registro = self.repo.por_hash("dispositivo", self._hash("dispositivo", str(dispositivo or "")))
        if registro is None or registro.usado_em is not None or registro.expira_em <= agora:
            raise AuthenticationFailed("Entre de novo.")
        user = self.repo.usuario(registro.user_id)
        if user is None or not user.is_active or self.repo.e_tecnico(user.id) \
                or (user.bloqueado_ate is not None and user.bloqueado_ate > agora):
            raise AuthenticationFailed("Entre de novo.")
        resposta = self._sessao(user, ip, user_agent, {"via": "navegador_lembrado"})
        resposta["lembrado_ate"] = registro.expira_em
        return resposta

    def sair_do_navegador(self, dispositivo: str) -> None:
        """"Sair" num navegador confiável: o lembrete dele deixa de valer (o próximo login pede o código)."""
        registro = self.repo.por_hash("dispositivo", self._hash("dispositivo", str(dispositivo or "")), travar=True)
        if registro is not None and registro.usado_em is None:
            self.repo.usar(registro, self._agora())

    def abrir_sessao(self, user: Any, ip: str | None, user_agent: str | None, detalhes: dict[str, Any],
                     janela: str | None = None) -> dict[str, Any]:
        """A mesma sessão do login por senha, para quem já provou quem é por outro caminho (login
        Microsoft, 27/11/2026). Audita ``login_succeeded`` com o ``via``."""
        return self._sessao(user, ip, user_agent, detalhes, janela=janela)

    def _sessao(self, user: Any, ip: str | None, user_agent: str | None, detalhes: dict[str, Any], aviso: str | None = None,
                janela: str | None = None) -> dict[str, Any]:
        agora = self._agora()
        user.last_login_at = agora
        self.repo.salvar()
        self._auditar("login_succeeded", user.id, ip, user_agent, {"email": user.email, **detalhes, **({"janela": janela} if janela else {})})
        resposta = {"access_token": self.jwt.create_access_token(str(user.id), janela=janela), "token_type": "bearer",
                    **({"janela": janela} if janela else {}), **({"aviso": aviso} if aviso else {})}
        if janela:
            # ADR-044: a janela guarda este lembrete (cifrado pela conta do Windows) e entra sozinha da próxima vez.
            lembrete = secrets.token_urlsafe(32)
            self.repo.criar(user_id=user.id, tipo="janela", hash=self._hash("janela", lembrete), expira_em=agora + JANELA_LEMBRADA,
                            agora=agora, ip=ip, dados={"janela": janela})
            resposta["lembrete"] = lembrete
        return resposta

    def renovar_janela(self, lembrete: str, janela: str, ip: str | None = None, user_agent: str | None = None) -> dict[str, Any]:
        """ADR-044: a janela da máquina entra sozinha com o lembrete que guardou (vale uma vez; sai um novo)."""
        agora = self._agora()
        registro = self.repo.por_hash("janela", self._hash("janela", str(lembrete or "")), travar=True)
        if registro is None or registro.usado_em is not None or registro.expira_em <= agora \
                or (registro.dados or {}).get("janela") != janela:
            raise AuthenticationFailed("Entre de novo nesta máquina.")
        user = self.repo.usuario(registro.user_id)
        self.repo.usar(registro, agora)
        if user is None or not user.is_active or self.repo.e_tecnico(user.id):
            raise AuthenticationFailed("Entre de novo nesta máquina.")
        return self._sessao(user, ip, user_agent, {"via": "janela_lembrada"}, janela=janela)

    def esquecer_janela(self, lembrete: str) -> None:
        """"Sair" na janela: o lembrete deixa de valer."""
        registro = self.repo.por_hash("janela", self._hash("janela", str(lembrete or "")), travar=True)
        if registro is not None and registro.usado_em is None:
            self.repo.usar(registro, self._agora())

    # -- senha ------------------------------------------------------------------------------------
    def esqueci(self, email: str, ip: str | None = None) -> None:
        """Responde sempre igual (não revela se a conta existe)."""
        agora = self._agora()
        user = self.repo.usuario_por_email(str(email or "").strip().lower())
        if user is None or not user.is_active or self.repo.e_tecnico(user.id) or not recebe_email(user.email):
            return
        if self.repo.criados_desde(user.id, ("redefinir", "convite"), agora - timedelta(minutes=15)) >= LINKS_POR_15_MIN:
            return
        self._mandar_link(user, "redefinir" if senha_definida(user) else "convite", ip)

    def convidar(self, user_id: int, ip: str | None = None) -> bool:
        """Ao criar a pessoa (ou "mandar o link de novo"): link para criar a senha, 48 h."""
        user = self.repo.usuario(user_id)
        if user is None or not recebe_email(user.email) or self.enviar is None:
            return False
        return self._mandar_link(user, "convite", ip)

    def _mandar_link(self, user: Any, tipo: str, ip: str | None) -> bool:
        agora = self._agora()
        self.repo.invalidar(user.id, ("redefinir", "convite"), agora)  # só o link mais novo vale
        token = secrets.token_urlsafe(32)
        self.repo.criar(user_id=user.id, tipo=tipo, hash=self._hash(tipo, token), agora=agora, ip=ip,
                        expira_em=agora + (CONVITE if tipo == "convite" else REDEFINIR))
        link = f"{self.frontend_url}/redefinir-senha#t={token}"
        if tipo == "convite":
            enviou = self._enviar(user.email, "Crie sua senha · Portal de Automações", _email(
                "Você ganhou acesso ao Portal de Automações",
                "Crie a sua senha pelo botão abaixo. O link vale 48 horas e só pode ser usado uma vez.", ("Criar minha senha", link),
                saudacao=_ola(user.name), previa="Crie a sua senha para entrar no Portal de Automações."), "convite")
        else:
            enviou = self._enviar(user.email, "Redefinir sua senha · Portal de Automações", _email(
                "Redefinir a sua senha",
                "Recebemos um pedido para criar uma senha nova. O link vale 1 hora e só pode ser usado uma vez. "
                "Se não foi você, ignore este e-mail: a senha continua a mesma.",
                ("Criar nova senha", link), saudacao=_ola(user.name), previa="O link para criar uma senha nova vale 1 hora."),
                "redefinir")
        self._auditar("senha.link_enviado", user.id, ip, None, {"tipo": tipo, "enviado": enviou})
        return enviou

    def ver_link(self, token: str) -> dict[str, Any]:
        registro, user = self._link(token)
        return {"tipo": registro.tipo, "email": user.email, "nome": user.name, "vale_ate": registro.expira_em}

    def definir_senha(self, token: str, senha: str, ip: str | None = None) -> None:
        registro, user = self._link(token, travar=True)
        conferir_senha(senha, user.email)
        agora = self._agora()
        user.password_hash = self.senhas.hash(senha)
        user.falhas_login, user.bloqueado_ate = 0, None
        self.repo.usar(registro, agora)
        self.repo.invalidar(user.id, ("redefinir", "convite", "codigo", "desafio", "dispositivo", "janela"), agora)
        self._auditar("senha.criada" if registro.tipo == "convite" else "senha.redefinida", user.id, ip, None, {})
        if registro.tipo == "redefinir":
            self._enviar(user.email, "Sua senha foi alterada · Portal de Automações", _email(
                "Sua senha foi alterada",
                "A senha da sua conta no Portal de Automações foi alterada agora, pelo link do e-mail. "
                "Se não foi você, use Esqueci a senha no login e avise a TI.", None,
                saudacao=_ola(user.name), detalhes=[("Quando", _quando(agora))]), "senha_alterada")

    def _link(self, token: str, travar: bool = False) -> tuple[Any, Any]:
        agora = self._agora()
        for tipo in ("redefinir", "convite"):
            registro = self.repo.por_hash(tipo, self._hash(tipo, str(token or "")), travar=travar)
            if registro is not None:
                break
        user = self.repo.usuario(registro.user_id) if registro is not None else None
        if registro is None or user is None or not user.is_active:
            raise LinkInvalido("Este link não vale. Peça outro em Esqueci a senha.")
        if registro.usado_em is not None:
            raise LinkInvalido("Este link já foi usado. Se precisar, peça outro em Esqueci a senha.")
        if registro.expira_em <= agora:
            raise LinkInvalido("Este link venceu. Peça outro em Esqueci a senha.")
        return registro, user

    def trocar_senha(self, user_id: int, atual: str, nova: str, ip: str | None = None) -> None:
        user = self.repo.usuario(user_id)
        if user is None or not senha_definida(user):
            raise SenhaFraca("Esta conta ainda não tem senha: use o link do e-mail.")
        try:
            confere = self.senhas.verify(atual, user.password_hash)
        except ValueError:
            confere = False
        if not confere:
            self._auditar("senha.troca_recusada", user.id, ip, None, {})
            raise SenhaFraca("A senha atual não confere.")
        if atual == nova:
            raise SenhaFraca("A senha nova precisa ser diferente da atual.")
        conferir_senha(nova, user.email)
        agora = self._agora()
        user.password_hash = self.senhas.hash(nova)
        self.repo.invalidar(user.id, ("redefinir", "convite", "dispositivo", "janela"), agora)
        self.repo.salvar()
        self._auditar("senha.trocada", user.id, ip, None, {})
        self._enviar(user.email, "Sua senha foi alterada · Portal de Automações", _email(
            "Sua senha foi alterada",
            "A senha da sua conta no Portal de Automações foi alterada agora, pelo seu perfil. "
            "Se não foi você, use Esqueci a senha no login e avise a TI.", None,
            saudacao=_ola(user.name), detalhes=[("Quando", _quando(agora))]), "senha_alterada")

    def navegadores(self, user_id: int) -> list[dict[str, Any]]:
        return [{"id": d.id, "desde": d.criado_em, "vale_ate": d.expira_em, "navegador": (d.dados or {}).get("navegador")}
                for d in self.repo.dispositivos(user_id, self._agora())]

    def esquecer_navegadores(self, user_id: int) -> int:
        quantos = self.repo.invalidar(user_id, ("dispositivo",), self._agora())
        self._auditar("navegadores.esquecidos", user_id, None, None, {"quantos": quantos})
        return quantos

    # -- apoio -------------------------------------------------------------------------------------
    def _enviar(self, para: str, assunto: str, corpo: str, tipo: str) -> bool:
        if self.enviar is None or not recebe_email(para):
            return False
        try:
            return bool(self.enviar(para, assunto, corpo, tipo))
        except Exception:  # noqa: BLE001 - aviso por e-mail não pode quebrar a troca de senha
            return False

    def _auditar(self, acao: str, user_id: int | None, ip: str | None, user_agent: str | None, dados: dict[str, Any]) -> None:
        recurso = str(user_id) if user_id is not None else "desconhecido"
        self.auditoria.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type="user", actor_id=recurso if user_id else None,
                                         action=acao, resource_type="user", resource_id=recurso, metadata=dados, ip=ip,
                                         user_agent=user_agent, occurred_at=self._agora()))


AZUL = "#102947"
TEXTO = "#1d2330"
APAGADO = "#5d6677"
FUNDO = "#f3f5f8"
MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019


def _primeiro_nome(nome: str | None) -> str:
    return (str(nome or "").strip().split() or [""])[0]


def _ola(nome: str | None) -> str | None:
    primeiro = _primeiro_nome(nome)
    return f"Olá, {primeiro}." if primeiro else None


def _navegador(user_agent: str | None) -> str | None:
    """Nome curto do navegador e do sistema, para a pessoa reconhecer o pedido no e-mail."""
    texto = user_agent or ""
    navegador = next((nome for chave, nome in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                                 ("Chrome/", "Chrome"), ("Safari/", "Safari")) if chave in texto), None)
    sistema = next((nome for chave, nome in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"),
                                               ("Mac OS", "macOS"), ("Linux", "Linux")) if chave in texto), None)
    partes = [p for p in (navegador, sistema) if p]
    return " no ".join(partes) if partes else None


def _quando(momento: datetime) -> str:
    local = momento.astimezone(BRASILIA)
    return f"{local.day:02d} {MESES[local.month - 1]} {local.year}, {local:%H:%M}"


def _email(titulo: str, texto: str, botao: tuple[str, str] | None, *, saudacao: str | None = None,
           destaque: str | None = None, detalhes: list[tuple[str, str]] | None = None, previa: str | None = None,
           rodape: str = "Mensagem automática do Portal de Automações. Não responda este e-mail.") -> str:
    """E-mail de acesso no padrão Biason: tabelas com estilos inline e cores fixas (Outlook, Gmail, tema
    claro e escuro). ``titulo`` é HTML pronto; os demais textos são escapados aqui."""
    e = html.escape
    fonte = "font-family:Segoe UI,Arial,Helvetica,sans-serif"
    partes: list[str] = []
    if saudacao:
        partes.append(f"<p style='margin:0 0 6px;font-size:15px;color:{APAGADO}'>{e(saudacao)}</p>")
    partes.append(f"<p style='margin:0 0 18px;font-size:20px;line-height:1.35;font-weight:600;color:{TEXTO}'>{titulo}</p>")
    if destaque:
        partes.append(
            "<table role='presentation' cellpadding='0' cellspacing='0' style='margin:0 0 20px'><tr>"
            f"<td style='background:{FUNDO};border:1px solid #d9dee7;border-radius:10px;padding:14px 26px;"
            "font-family:Consolas,\"Courier New\",monospace;font-size:34px;font-weight:700;letter-spacing:10px;"
            f"color:{AZUL}'>{e(destaque)}</td></tr></table>")
    partes.append(f"<p style='margin:0 0 18px;font-size:14px;line-height:1.6;color:#3b4456'>{e(texto)}</p>")
    if botao:
        partes.append(
            "<table role='presentation' cellpadding='0' cellspacing='0' style='margin:0 0 20px'><tr>"
            f"<td style='background:{AZUL};border-radius:8px'><a href='{e(botao[1], quote=True)}' "
            f"style='display:inline-block;padding:12px 24px;{fonte};font-size:15px;font-weight:600;color:#ffffff;"
            f"text-decoration:none'>{e(botao[0])}</a></td></tr></table>")
    if detalhes:
        linhas = "".join(
            f"<tr><td style='padding:3px 18px 3px 0;font-size:13px;color:{APAGADO};white-space:nowrap'>{e(rotulo)}</td>"
            f"<td style='padding:3px 0;font-size:13px;color:{TEXTO}'>{e(valor)}</td></tr>" for rotulo, valor in detalhes)
        partes.append("<table role='presentation' width='100%' cellpadding='0' cellspacing='0' "
                      f"style='border-top:1px solid #e3e7ee'><tr><td style='padding-top:14px'>"
                      f"<table role='presentation' cellpadding='0' cellspacing='0'>{linhas}</table></td></tr></table>")
    oculto = (f"<div style='display:none;max-height:0;overflow:hidden;opacity:0;color:transparent'>{e(previa)}</div>"
              if previa else "")
    return (
        "<!DOCTYPE html><html lang='pt-BR'><head><meta charset='utf-8'><meta name='color-scheme' content='light'>"
        f"<meta name='supported-color-schemes' content='light'></head><body style='margin:0;padding:0;background:{FUNDO}'>"
        f"{oculto}<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='background:{FUNDO};{fonte}'>"
        "<tr><td align='center' style='padding:28px 12px'>"
        "<table role='presentation' width='100%' cellpadding='0' cellspacing='0' style='max-width:560px'>"
        f"<tr><td style='background:{AZUL};border-radius:12px 12px 0 0;padding:18px 28px;{fonte}'>"
        "<span style='font-size:13px;font-weight:700;letter-spacing:.18em;color:#ffffff'>BIASON</span>"
        "<span style='font-size:13px;color:#9fb3cc'>&nbsp;&nbsp;·&nbsp;&nbsp;Portal de Automações</span></td></tr>"
        f"<tr><td style='background:#ffffff;border:1px solid #e3e7ee;border-top:0;border-radius:0 0 12px 12px;padding:28px;{fonte}'>"
        f"{''.join(partes)}</td></tr>"
        f"<tr><td style='padding:16px 8px 0;font-size:12px;line-height:1.5;color:{APAGADO};text-align:center;{fonte}'>"
        f"{e(rodape)}</td></tr></table></td></tr></table></body></html>")


def email_do_codigo(codigo: str, nome: str, quando: datetime, ip: str | None, user_agent: str | None) -> str:
    """O e-mail do código de 6 dígitos: o código em destaque e de onde veio o pedido."""
    detalhes = [("Pedido em", _quando(quando))]
    navegador = _navegador(user_agent)
    if navegador:
        detalhes.append(("Navegador", navegador))
    if ip:
        detalhes.append(("Endereço", ip))
    return _email(
        "Seu código de acesso",
        "Digite este código na tela de login. Ele vale 10 minutos e só pode ser usado uma vez. "
        "Se não foi você que tentou entrar, ignore este e-mail e troque a sua senha.", None,
        saudacao=_ola(nome), destaque=codigo, detalhes=detalhes,
        previa=f"{codigo} é o seu código de acesso. Vale 10 minutos.")
