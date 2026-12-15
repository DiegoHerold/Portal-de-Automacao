"""Publicação assinada (Catalog, Fase 2 do Agent novo, 27/11/2026). Desenho: ``docs/agent/plano.md``,
seção 5; formato: ``contracts/release/v1``.

Caminho de uma versão com pacote:

1. ``preparar``: monta o manifesto da versão a partir do pacote guardado (tipo, chave, versão, piso,
   data, commit, SHA-256 e tamanho do pacote e de cada arquivo do ZIP) e grava o **pedido de
   assinatura**: manifesto e hash fixos, 10 minutos, uso único. A tela mostra isso antes do login.
2. ``iniciar``: a pessoa confirma; o pedido passa a esperar a volta da Microsoft (o login em si é do
   Access: ``ReautenticacaoMicrosoft``, com ``prompt=login`` e a conta do publicador).
3. ``concluir`` (na volta, com o access token do Key Vault só na memória): confere de novo o pedido,
   a versão e o pacote, a raiz e a declaração de chaves; lê a chave de conteúdo do Key Vault e exige
   que ela esteja declarada com o papel ``conteudo``; pede a assinatura do digest; **confere a
   assinatura localmente com a chave declarada** antes de gravar; grava o envelope, a assinatura no
   pacote e publica a versão (se ainda não estava). Qualquer recusa: nada é gravado além do pedido
   (recusado, com o motivo) e da auditoria.

O manifesto leva a ``entrada`` (como o Agent roda o pacote), tirada do automation.yaml da versão.

Sem Key Vault (Fase 5 do Agent novo, 30/11/2026), assina-se **no PC** de quem publica, com a chave de
conteúdo cifrada com senha (``tools/publicacao``):

1. ``preparar(no_pc=True)``: o mesmo pedido (manifesto e hash fixos), válido por 24 h, e o documento
   ``pedido-de-assinatura.json`` (``contracts/release/v1/pedido-de-assinatura``) que a tela baixa.
2. A ferramenta, no PC, confere o pedido, mostra o que vai assinar, pede SIM e a senha e grava o
   ``manifesto-assinado.json``.
3. ``receber_assinatura``: o envelope enviado passa pela cadeia inteira (raiz do repositório, declaração
   vigente, chave de papel ``conteudo``, assinatura), o manifesto tem de ser o de um pedido desta versão
   ainda aberto e o pacote guardado tem de bater. Então grava como o caminho do Key Vault (envelope,
   assinatura no pacote, pedido assinado, auditoria, publica). Uma recusa não fecha o pedido: o mesmo
   arquivo pode voltar depois de acertada a causa (por exemplo, a declaração).

Declaração de chaves: ``preparar_declaracao`` lê as duas chaves públicas do Key Vault e gera o
``pedido-de-declaracao.json`` (a ferramenta da raiz assina fora do Portal); ``receber_declaracao``
confere a declaração assinada contra a raiz do repositório e exige sequência maior que a vigente.

O Agent só recebe pacote com a cadeia inteira válida: ``conferir_versao`` (fila e oferta) e
``para_o_agent`` (gateway). O modo direto não passa por aqui.
"""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Callable, Protocol
from uuid import uuid4

from modules.catalog.domain import publicacao as dominio
from modules.catalog.domain.errors import CatalogError
from modules.governance.domain.audit import AuditEvent
from modules.shared.infrastructure import confianca
from modules.shared.infrastructure.confianca import PublicacaoRecusada, Recusa
from modules.shared.infrastructure.contracts import validate_document

_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SCHEMA_DO_PEDIDO_NO_PC = "release/v1/pedido-de-assinatura.schema.json"


# -- porta do cofre (Azure Key Vault) --------------------------------------------------------------
@dataclass(frozen=True)
class ChaveDoCofre:
    nome: str
    versao: str
    chave_publica: str  # PEM SPKI P-256


class CofreIndisponivel(Exception):
    """O Key Vault recusou, não respondeu ou devolveu algo fora do formato. Nunca leva o token."""

    def __init__(self, detalhe: str) -> None:
        super().__init__(detalhe)
        self.detalhe = detalhe


class CofreDeChaves(Protocol):
    def chave(self, token: str, nome: str) -> ChaveDoCofre: ...

    def assinar(self, token: str, chave: ChaveDoCofre, digest_b64url: str) -> str: ...


# -- erros e resultados ----------------------------------------------------------------------------
class ChaveDoPortalIndisponivel(Exception):
    """Agent 0.5.0 (ADR-066): a pasta da chave do Portal não tem um par de chave de conteúdo cifrada utilizável."""


class SenhaDaChaveRecusada(Exception):
    """A senha não abre a chave do Portal. Nunca diz mais que isso (nem o tamanho, nem o motivo)."""


class ChaveParaAssinar(Protocol):
    """A chave de conteúdo do Portal: ``key_id`` sem senha; ``abrir`` só na memória, com a senha da tela."""

    def key_id(self) -> str: ...

    def abrir(self, senha: str) -> Any: ...


class TentativasDaSenha:
    """Senha errada para a chave do Portal: no máximo ``maximo`` por pessoa em ``janela_s`` (na memória do processo).
    Só os erros contam; uma assinatura certa não zera a janela."""

    def __init__(self, maximo: int = 5, janela_s: float = 900.0, relogio: Callable[[], float] | None = None) -> None:
        import time

        self.maximo, self.janela_s = maximo, janela_s
        self._relogio = relogio or time.monotonic
        self._erros: dict[int, list[float]] = {}

    def _recentes(self, user_id: int) -> list[float]:
        limite = self._relogio() - self.janela_s
        recentes = [t for t in self._erros.get(user_id, []) if t > limite]
        self._erros[user_id] = recentes
        return recentes

    def bloqueada(self, user_id: int) -> bool:
        return len(self._recentes(user_id)) >= self.maximo

    def errou(self, user_id: int) -> None:
        self._recentes(user_id).append(self._relogio())


TENTATIVAS_DA_SENHA = TentativasDaSenha()
MAXIMO_DE_VERSOES_POR_ASSINATURA = 20


class PublicacaoRecusadaNoPortal(Exception):
    """Recusa síncrona (preparar, iniciar, receber declaração): a mensagem vai para a tela."""

    def __init__(self, mensagem: str, status: int = 422, codigo: str | None = None, motivo: str | None = None) -> None:
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status
        self.codigo = codigo
        self.motivo = motivo


@dataclass(frozen=True)
class ConfigDaPublicacao:
    ativa: bool
    faltando: tuple[str, ...] = ()
    cofre: str = ""
    chave_agent: str = ""
    chave_conteudo: str = ""


@dataclass(frozen=True)
class ResultadoDaAssinatura:
    automation_id: int | None
    version_id: int | None
    motivo: str | None = None
    codigo: str | None = None

    @property
    def assinada(self) -> bool:
        return self.motivo is None


@dataclass(frozen=True)
class Pacote:
    id: str
    status: str
    sha256: str
    tamanho: int
    bucket: str | None
    object_key: str | None


@dataclass(frozen=True)
class VersaoParaAssinar:
    id: int
    automation_id: int
    automation_key: str | None
    automation_nome: str
    versao: str
    status: str
    externa: bool
    commit: str | None
    exigida: bool
    pacote: Pacote | None
    manifesto: dict[str, Any] | None = None  # o automation.yaml da versão, já lido (normalizado)


def _iso(momento: datetime | None) -> str | None:
    return momento.astimezone(UTC).isoformat().replace("+00:00", "Z") if momento else None


TIPO_PASTA = "pasta"


class PublicacaoAssinada:
    def __init__(self, repo: Any, auditoria: Any, config: ConfigDaPublicacao, *, cofre: CofreDeChaves | None = None,
                 raiz: Callable[[], str | None] = confianca.carregar_raiz,
                 gravar_raiz: Callable[[str], str] = confianca.gravar_raiz,
                 ler_pacote: Callable[[str, str], Path | bytes] | None = None,
                 conferir_publicavel: Callable[[int, int], Any] | None = None,
                 publicar: Callable[[int, int, int], Any] | None = None,
                 transacao: Any = None, agora: Callable[[], datetime] | None = None,
                 conferir_python: Callable[[str], bool] | None = None, chave_do_portal: ChaveParaAssinar | None = None,
                 tentativas: TentativasDaSenha | None = None,
                 declaracoes_locais: Callable[[], list[bytes]] | None = None) -> None:
        self.repo = repo
        self._declaracoes_locais = declaracoes_locais
        self.auditoria = auditoria
        self.config = config
        self.cofre = cofre
        self._raiz = raiz
        self._gravar_raiz = gravar_raiz
        self._ler_pacote = ler_pacote
        self._conferir_publicavel = conferir_publicavel
        self._publicar = publicar
        self._conferir_python = conferir_python
        self._chave_do_portal = chave_do_portal
        self._tentativas = tentativas or TENTATIVAS_DA_SENHA
        self.transacao = transacao
        self._agora = agora or (lambda: datetime.now(UTC))
        self._declaracao_lida: tuple[Any, str | None, str | None] | None = None

    # -- leitura --------------------------------------------------------------------------------------
    def _declaracao(self) -> tuple[confianca.DeclaracaoVerificada | None, str | None, str | None]:
        """(declaração vigente verificada, código, detalhe). Lida uma vez por instância."""
        if self._declaracao_lida is None:
            raiz = self._raiz()
            vigente = self.repo.declaracao_vigente()
            if raiz is None:
                self._declaracao_lida = (None, Recusa.RAIZ_INVALIDA.value, "raiz não criada")
            elif vigente is None:
                self._declaracao_lida = (None, dominio.SEM_DECLARACAO, "nenhuma declaração de chaves recebida")
            else:
                try:
                    verificada = confianca.verificar_declaracao(vigente.documento, raiz=raiz, agora=self._agora(),
                                                                sequencia_vista=vigente.sequencia)
                    self._declaracao_lida = (verificada, None, None)
                except PublicacaoRecusada as exc:
                    self._declaracao_lida = (None, exc.codigo.value, exc.detalhe)
        return self._declaracao_lida

    def _estado(self, versao: VersaoParaAssinar, assinada: bool) -> str:
        return dominio.estado_da_assinatura(externa=versao.externa, tem_pacote=versao.pacote is not None,
                                            assinada=assinada, exigida=versao.exigida)

    def importar_declaracao_local(self) -> bool:
        """15/12/2026: sem declaração válida, procura o arquivo na pasta local do Portal (``declaracao*.json`` em
        ``local/`` ou na pasta da chave) e recebe como se a tela tivesse enviado; a cadeia é conferida igual. Devolve se
        passou a ter declaração válida (o chamador faz o commit)."""
        if self._declaracoes_locais is None or self._raiz() is None or self._declaracao()[0] is not None:
            return False
        for conteudo in self._declaracoes_locais():
            try:
                self.receber_declaracao(conteudo, None, None, "arquivo local do Portal")  # type: ignore[arg-type]
            except PublicacaoRecusadaNoPortal:
                continue
            self._declaracao_lida = None
        return self._declaracao()[0] is not None

    def estado_das_versoes(self, automation_id: int) -> dict[str, Any]:
        """O que a tela de versões mostra: o estado de cada versão e se dá para assinar agora."""
        publicadas = self.repo.publicacoes_da_automacao(automation_id)
        versoes = {}
        for versao in self.repo.versoes_da_automacao(automation_id):
            publicacao = publicadas.get(versao.id)
            estado = self._estado(versao, publicacao is not None)
            versoes[str(versao.id)] = {
                "estado": estado,
                "pode_assinar": dominio.pode_assinar(estado, versao.status),
                "assinada_em": _iso(publicacao.assinada_em) if publicacao else None,
                "key_id": publicacao.key_id if publicacao else None,
                "hash_do_manifesto": publicacao.manifesto_sha256 if publicacao else None,
            }
        declaracao, codigo, _ = self._declaracao()
        impedimento = self._impedimento_no_portal()
        return {"configurada": self.config.ativa, "assinar_no_pc": self.pronta_no_pc(),
                "assinar_no_portal": impedimento is None, "impedimento_no_portal": impedimento,
                "raiz_criada": self._raiz() is not None,
                "declaracao_valida": declaracao is not None, "declaracao_codigo": codigo, "versoes": versoes}

    def pronta_no_pc(self) -> bool:
        """Assinar no PC não depende do Key Vault: basta a raiz e uma declaração válida com chave de conteúdo."""
        if self._raiz() is None:
            return False
        declaracao, _, _ = self._declaracao()
        return declaracao is not None and bool(declaracao.chaves_do_papel("conteudo"))

    def _impedimento_no_portal(self) -> str | None:
        if self._chave_do_portal is None or not self._chave_do_portal.existe():
            return "sem_configuracao"
        if self._raiz() is None:
            return "sem_raiz"
        declaracao, _, _ = self._declaracao()
        if declaracao is None:
            return "declaracao_invalida"
        try:
            key_id = self._chave_do_portal.key_id()
        except ChaveDoPortalIndisponivel:
            return "chave_indisponivel"
        if key_id not in {c.key_id for c in declaracao.chaves_do_papel("conteudo")}:
            return "chave_fora_da_declaracao"
        return None

    def instalar_chave_do_portal(self, conteudo: bytes, senha: str, user_id: int, ip: str | None = None,
                                 user_agent: str | None = None) -> dict[str, Any]:
        """A chave de conteúdo que assina no Portal, instalada pela tela (15/12/2026): a privada cifrada e a senha dela.
        Só aceita a chave que a declaração vigente lista como de conteúdo. A senha nunca é guardada."""
        if self._chave_do_portal is None:
            raise PublicacaoRecusadaNoPortal("Este Portal não tem pasta para a chave de assinatura.", 409)
        if self._raiz() is None:
            raise PublicacaoRecusadaNoPortal(dominio.TEXTOS[dominio.RAIZ_NAO_CRIADA], 409, Recusa.RAIZ_INVALIDA.value)
        declaracao, codigo, _ = self._declaracao()
        if declaracao is None:
            raise PublicacaoRecusadaNoPortal(f"{dominio.TEXTOS[dominio.DECLARACAO_INVALIDA]} ({codigo})", 409, codigo)
        declaradas = {c.key_id for c in declaracao.chaves_do_papel("conteudo")}

        def aceitar(key_id: str) -> str | None:
            if key_id in declaradas:
                return None
            return (f"esta chave ({key_id}) não está na declaração vigente como chave de conteúdo; use a chave de "
                    "conteúdo declarada ou atualize a declaração em Configurações › Publicação")

        try:
            key_id = self._chave_do_portal.instalar(conteudo, senha, aceitar)
        except SenhaDaChaveRecusada:
            self._auditar("publicacao.chave_recusada", user_id, None, ip, user_agent, {"motivo": "senha"})
            raise PublicacaoRecusadaNoPortal("A senha não abre esta chave.", 422, "SENHA_RECUSADA") from None
        except ChaveDoPortalIndisponivel as exc:
            self._auditar("publicacao.chave_recusada", user_id, None, ip, user_agent, {"motivo": str(exc)[:300]})
            raise PublicacaoRecusadaNoPortal(f"Chave recusada: {exc}.", 422, "CHAVE_RECUSADA") from None
        self._auditar("publicacao.chave_instalada", user_id, None, ip, user_agent, {"key_id": key_id})
        return {"key_id": key_id, "assinar_no_portal": self.pronta_no_portal()}

    def pronta_no_portal(self) -> bool:
        """Agent 0.5.0 (ADR-066): o Portal tem a chave de conteúdo cifrada e a declaração vigente a aceita."""
        return self._impedimento_no_portal() is None

    # -- 1. o pedido de assinatura ---------------------------------------------------------------------
    def _exigir_ativa(self) -> None:
        if not self.config.ativa:
            raise PublicacaoRecusadaNoPortal("A publicação assinada não está configurada neste Portal.", 404)

    def _exigir_cadeia(self) -> confianca.DeclaracaoVerificada:
        if self._raiz() is None:
            raise PublicacaoRecusadaNoPortal(dominio.TEXTOS[dominio.RAIZ_NAO_CRIADA], 409, Recusa.RAIZ_INVALIDA.value)
        declaracao, codigo, _ = self._declaracao()
        if declaracao is None:
            raise PublicacaoRecusadaNoPortal(f"{dominio.TEXTOS[dominio.DECLARACAO_INVALIDA]} ({codigo})", 409, codigo)
        if not declaracao.chaves_do_papel("conteudo"):
            raise PublicacaoRecusadaNoPortal("A declaração de chaves vigente não tem chave de conteúdo.", 409,
                                             Recusa.CHAVE_DESCONHECIDA.value)
        return declaracao

    def preparar(self, version_id: int, user_id: int, ip: str | None = None, user_agent: str | None = None,
                 *, no_pc: bool = False, origem: str | None = None) -> dict[str, Any]:
        """O pedido de assinatura. ``no_pc``: para assinar no PC (sem Key Vault), vale 24 h e traz o
        ``documento`` (``pedido-de-assinatura.json``) que a ferramenta lê."""
        if not no_pc:
            self._exigir_ativa()
        versao = self.repo.versao(version_id)
        if versao is None:
            raise PublicacaoRecusadaNoPortal("Versão não encontrada.", 404)
        estado = self._estado(versao, self.repo.publicacao_da_versao(version_id) is not None)
        if estado == dominio.ASSINADA:
            raise PublicacaoRecusadaNoPortal("Esta versão já está assinada.", 409)
        if estado == dominio.NAO_SE_APLICA:
            raise PublicacaoRecusadaNoPortal("Esta versão não tem pacote para assinar (automação do modo direto ou sem pacote).")
        if not dominio.pode_assinar(estado, versao.status):
            raise PublicacaoRecusadaNoPortal("Versão bloqueada ou depreciada não é assinada.")
        declaracao = self._exigir_cadeia()
        try:
            self._conferir_publicavel(versao.automation_id, versao.id)
        except CatalogError as exc:
            raise PublicacaoRecusadaNoPortal(f"A versão ainda não pode ser publicada: {exc}") from exc
        manifesto = self._montar_manifesto(versao)
        agora = self._agora()
        resumo = confianca.digest(manifesto).hex()
        validade = dominio.PEDIDO_NO_PC_VALE if no_pc else dominio.PEDIDO_VALE
        pedido = self.repo.criar_pedido(id=f"pas_{uuid4().hex[:24]}", version_id=versao.id, manifesto=manifesto,
                                        manifesto_sha256=resumo, criado_por=user_id, agora=agora,
                                        expira_em=agora + validade, ip=ip)
        self._auditar("publicacao.pedido_criado", user_id, versao.id, ip, user_agent,
                      {"pedido": pedido.id, "automacao": versao.automation_key, "versao": versao.versao,
                       "hash_do_manifesto": resumo, "origem": origem or ("pc" if no_pc else None)})
        previa = {
            "pedido": pedido.id, "expira_em": _iso(pedido.expira_em), "versao_id": versao.id,
            "automation_id": versao.automation_id, "automacao": versao.automation_nome,
            "tipo": manifesto["tipo"], "chave": manifesto["chave"], "versao": manifesto["versao"],
            "versao_minima": manifesto["versao_minima"], "publicado_em": manifesto["publicado_em"],
            "commit": manifesto.get("commit"), "pacote": manifesto["pacote"], "arquivos": len(manifesto.get("arquivos") or []),
            "entrada": manifesto["entrada"], "hash_do_manifesto": resumo, "chave_do_cofre": self.config.chave_conteudo,
            "chaves_declaradas": [c.key_id for c in declaracao.chaves_do_papel("conteudo")],
            "declaracao": declaracao.sequencia, "manifesto": manifesto,
        }
        if no_pc:
            previa["documento"] = self._documento_do_pedido(pedido.id, versao, manifesto, resumo, agora, pedido.expira_em)
        return previa

    def _documento_do_pedido(self, pedido_id: str, versao: VersaoParaAssinar, manifesto: dict[str, Any], resumo: str,
                             agora: datetime, expira_em: datetime) -> dict[str, Any]:
        """``pedido-de-assinatura.json`` (``contracts/release/v1/pedido-de-assinatura``): o que a ferramenta do PC lê."""
        nome = " ".join((versao.automation_nome or versao.automation_key or "automação").split())[:200]
        documento = {"formato": dominio.FORMATO_DO_PEDIDO_NO_PC, "pedido": pedido_id, "versao_id": versao.id,
                     "automacao": nome, "gerado_em": confianca.formatar_data(agora),
                     "valido_ate": confianca.formatar_data(expira_em), "hash_do_manifesto": resumo, "manifesto": manifesto}
        erro = validate_document(SCHEMA_DO_PEDIDO_NO_PC, documento)
        if erro is not None:  # não acontece com um manifesto que passou pelo contrato; falha fechada se acontecer
            raise PublicacaoRecusadaNoPortal(f"O pedido de assinatura sai do contrato: {erro.path or '(raiz)'}: {erro.message}")
        return documento

    def _montar_manifesto(self, versao: VersaoParaAssinar) -> dict[str, Any]:
        pacote = versao.pacote
        if pacote is None or not pacote.bucket or not pacote.object_key:
            raise PublicacaoRecusadaNoPortal("A versão não tem pacote guardado.")
        try:
            conteudo = self._ler_pacote(pacote.bucket, pacote.object_key)
        except (OSError, ValueError) as exc:
            raise PublicacaoRecusadaNoPortal("O arquivo do pacote não está no armazenamento.", 409) from exc
        commit = (versao.commit or "").strip().lower()
        try:
            entrada = dominio.entrada_da_versao(versao.manifesto)
        except dominio.EntradaInvalida as exc:
            raise PublicacaoRecusadaNoPortal(str(exc)) from exc
        try:
            manifesto = confianca.montar_manifesto(
                tipo=dominio.TIPO_DA_AUTOMACAO, chave=str(versao.automation_key or ""), versao=versao.versao,
                versao_minima=dominio.PISO_INICIAL, publicado_em=self._agora(), pacote=conteudo,
                commit=commit if _COMMIT.fullmatch(commit) else None, listar_arquivos=True, entrada=entrada)
        except PublicacaoRecusada as exc:
            raise PublicacaoRecusadaNoPortal(f"O manifesto desta versão sai do contrato: {exc.detalhe}") from exc
        if (manifesto["pacote"]["sha256"] != (pacote.sha256 or "").lower()
                or manifesto["pacote"]["tamanho"] != pacote.tamanho):
            raise PublicacaoRecusadaNoPortal("O arquivo do pacote no armazenamento não confere com o registrado "
                                             "(SHA-256 ou tamanho).", 409)
        return manifesto

    # -- 2. a pessoa confirma e vai à Microsoft ---------------------------------------------------------
    def revisar_para_envio(self, version_id: int, manifesto: dict[str, Any], *,
                           exigir_python_publicado: bool = True) -> str | None:
        """Valida a estrutura do ZIP e confere os bytes com a prévia ou publicação assinada. Devolve o Python exato do
        pacote (``None`` fora do Python). ``exigir_python_publicado=False`` (a distribuição, Fase 3): o Python ainda
        não publicado em Runtimes não recusa; a prévia mostra a máquina como "requer intervenção"."""
        from modules.catalog.infrastructure.package_validation import ZipPackageValidator

        versao = self.repo.versao(version_id)
        pacote = versao.pacote if versao else None
        if pacote is None or not pacote.bucket or not pacote.object_key:
            raise PublicacaoRecusadaNoPortal("O pacote desta versão está indisponível.", 409)
        try:
            arquivo = self._ler_pacote(pacote.bucket, pacote.object_key)
            confianca.verificar_pacote(manifesto, arquivo)
            validacao = ZipPackageValidator().validate_zip_package(arquivo, max_size_bytes=pacote.tamanho)
        except (OSError, ValueError) as exc:
            raise PublicacaoRecusadaNoPortal("O ZIP não confere com o manifesto revisado.", 409) from exc
        if not validacao["valid"]:
            erro = validacao["issues"][0]
            raise PublicacaoRecusadaNoPortal(f"O ZIP foi recusado na conferência ({erro['code']}).")
        if (manifesto.get("entrada") or {}).get("tipo") not in {"python-module", "python-function"}:
            return None
        try:
            with zipfile.ZipFile(BytesIO(arquivo) if isinstance(arquivo, bytes) else arquivo) as zip_:
                with zip_.open(".python-version") as marcador:
                    linhas = marcador.read(1024).decode("utf-8-sig").splitlines()
                python = next((l.strip() for l in linhas if l.strip() and not l.lstrip().startswith("#")), "")
                nomes = zip_.namelist()
                if "requirements.txt" in nomes and not any(n.startswith("wheels/") and n.endswith(".whl") for n in nomes):
                    raise PublicacaoRecusadaNoPortal("Inclua as wheels locais das dependências no pacote Python.")
        except (KeyError, UnicodeError) as exc:
            raise PublicacaoRecusadaNoPortal("O pacote precisa declarar o Python em .python-version.") from exc
        if not re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", python):
            raise PublicacaoRecusadaNoPortal("Informe uma versão exata do Python em .python-version.")
        if exigir_python_publicado and self._conferir_python and not self._conferir_python(python):
            raise PublicacaoRecusadaNoPortal(f"O runtime assinado python {python} está indisponível no Portal.")
        return python

    def python_publicado(self, python: str) -> bool:
        """O runtime assinado ``python <versao>`` está em Runtimes e passa na cadeia."""
        return bool(self._conferir_python(python)) if self._conferir_python else False

    def python_declarado(self, version_id: int) -> str | None:
        """O Python exato que o pacote declara em ``.python-version``, sem conferir o pacote inteiro (a prévia da
        distribuição mostra; a criação confere tudo em ``conferir_envio_assinado``). ``None`` fora do Python ou sem
        o marcador legível."""
        publicacao = self.repo.publicacao_da_versao(version_id)
        manifesto = (publicacao.envelope or {}).get("manifesto") if publicacao is not None else None
        if not isinstance(manifesto, dict) or (manifesto.get("entrada") or {}).get("tipo") not in {"python-module", "python-function"}:
            return None
        versao = self.repo.versao(version_id)
        pacote = versao.pacote if versao else None
        if pacote is None or not pacote.bucket or not pacote.object_key or self._ler_pacote is None:
            return None
        try:
            arquivo = self._ler_pacote(pacote.bucket, pacote.object_key)
            with zipfile.ZipFile(BytesIO(arquivo) if isinstance(arquivo, bytes) else arquivo) as zip_:
                with zip_.open(".python-version") as marcador:
                    linhas = marcador.read(1024).decode("utf-8-sig").splitlines()
        except (OSError, KeyError, UnicodeError, ValueError, zipfile.BadZipFile):
            return None
        python = next((t.strip() for t in linhas if t.strip() and not t.lstrip().startswith("#")), "")
        return python if re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", python) else None

    def conferir_envio_assinado(self, version_id: int, *, exigir_python_publicado: bool = True) -> str | None:
        versao = self.repo.versao(version_id)
        publicacao = self.repo.publicacao_da_versao(version_id)
        if versao is None or versao.status != "published" or publicacao is None or publicacao.tipo != dominio.TIPO_DA_AUTOMACAO:
            raise PublicacaoRecusadaNoPortal("O envio exige uma versão publicada com pacote assinado.")
        try:
            self._conferir_publicavel(versao.automation_id, version_id)
        except CatalogError as exc:
            raise PublicacaoRecusadaNoPortal(str(exc)) from exc
        codigo = self.conferir_versao(version_id)
        if codigo:
            raise PublicacaoRecusadaNoPortal("A assinatura da versão foi recusada.", codigo=codigo)
        return self.revisar_para_envio(version_id, publicacao.envelope["manifesto"],
                                       exigir_python_publicado=exigir_python_publicado)

    def iniciar(self, pedido_id: str, version_id: int, user_id: int, *, destinos: list[str] | None = None) -> str:
        """O pedido passa a esperar a volta da Microsoft. Devolve a referência que vai no fluxo."""
        self._exigir_ativa()
        pedido = self.repo.pedido(pedido_id, travar=True) if pedido_id else None
        if pedido is None or pedido.automation_version_id != version_id or pedido.criado_por != user_id:
            raise PublicacaoRecusadaNoPortal("Pedido de assinatura não encontrado. Prepare de novo.", 404)
        if pedido.iniciado_em is not None or pedido.usado_em is not None:
            raise PublicacaoRecusadaNoPortal("Este pedido de assinatura já foi usado. Prepare de novo.", 409)
        if pedido.expira_em <= self._agora():
            raise PublicacaoRecusadaNoPortal("O pedido de assinatura venceu (10 minutos). Prepare de novo.", 410)
        if destinos:
            self.revisar_para_envio(version_id, pedido.manifesto)
            pedido.destinos = destinos
        pedido.iniciado_em = self._agora()
        self.repo.salvar()
        return pedido.id

    # -- 3. a volta: assinar ---------------------------------------------------------------------------
    def login_recusado(self, pedido_id: str | None, user_id: int | None, motivo: str) -> ResultadoDaAssinatura:
        """A Microsoft (ou a conferência do Access) recusou: o pedido morre com o mesmo motivo."""
        pedido = self.repo.pedido(pedido_id, travar=True) if pedido_id else None
        if pedido is None:
            return ResultadoDaAssinatura(None, None, motivo)
        versao = self.repo.versao(pedido.automation_version_id)
        self._fechar_pedido(pedido, "recusada", motivo, None, None)
        return ResultadoDaAssinatura(versao.automation_id if versao else None, pedido.automation_version_id, motivo)

    def concluir(self, pedido_id: str | None, user_id: int | None, token: str, oid: str,
                 ip: str | None = None, user_agent: str | None = None,
                 *, gravar_envio: Callable[[str | None], None] | None = None) -> ResultadoDaAssinatura:
        agora = self._agora()
        pedido = self.repo.pedido(pedido_id, travar=True) if pedido_id else None
        if pedido is None:
            self._auditar("publicacao.assinatura_recusada", user_id, None, ip, user_agent, {"motivo": dominio.PEDIDO_INVALIDO})
            return ResultadoDaAssinatura(None, None, dominio.PEDIDO_INVALIDO)
        versao = self.repo.versao(pedido.automation_version_id)

        def recusar(motivo: str, codigo: str | None = None, detalhe: str | None = None) -> ResultadoDaAssinatura:
            self._fechar_pedido(pedido, "recusada", motivo, codigo, oid)
            self._auditar("publicacao.assinatura_recusada", user_id, pedido.automation_version_id, ip, user_agent,
                          {"pedido": pedido.id, "motivo": motivo, "codigo": codigo, "detalhe": detalhe, "oid": oid})
            return ResultadoDaAssinatura(versao.automation_id if versao else None, pedido.automation_version_id, motivo, codigo)

        if (pedido.usado_em is not None or pedido.iniciado_em is None or pedido.expira_em <= agora
                or pedido.criado_por != user_id):
            return recusar(dominio.PEDIDO_INVALIDO)
        manifesto = pedido.manifesto
        assinada = versao is not None and self.repo.publicacao_da_versao(versao.id) is not None
        if (confianca.digest(manifesto).hex() != pedido.manifesto_sha256  # o que se assina é o que a tela mostrou
                or versao is None or not dominio.pode_assinar(self._estado(versao, assinada), versao.status)
                or versao.versao != manifesto.get("versao") or versao.pacote is None
                or (versao.pacote.sha256 or "").lower() != manifesto["pacote"]["sha256"]
                or versao.pacote.tamanho != manifesto["pacote"]["tamanho"]):
            return recusar(dominio.VERSAO_MUDOU)
        if self._raiz() is None:
            return recusar(dominio.RAIZ_NAO_CRIADA, Recusa.RAIZ_INVALIDA.value)
        declaracao, codigo, detalhe = self._declaracao()
        if declaracao is None:
            return recusar(dominio.DECLARACAO_INVALIDA, codigo, detalhe)
        try:
            self._conferir_publicavel(versao.automation_id, versao.id)  # antes de gastar uma assinatura no cofre
            python = self.revisar_para_envio(versao.id, manifesto) if gravar_envio is not None else None
        except CatalogError as exc:
            return recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200])
        except PublicacaoRecusadaNoPortal as exc:
            return recusar(dominio.VERSAO_MUDOU, None, str(exc)[:200])

        try:
            chave = self.cofre.chave(token, self.config.chave_conteudo)
        except CofreIndisponivel as exc:
            return recusar(dominio.COFRE_INDISPONIVEL, None, f"ler a chave: {exc.detalhe}")
        key_id = confianca.key_id(chave.chave_publica)
        declarada = declaracao.chaves.get(key_id)
        if declarada is None:
            return recusar(dominio.CHAVE_NAO_DECLARADA, Recusa.CHAVE_DESCONHECIDA.value, f"key_id {key_id}")
        if declarada.papel != confianca.PAPEL_DO_TIPO[manifesto["tipo"]]:
            return recusar(dominio.CHAVE_NAO_DECLARADA, Recusa.PAPEL_ERRADO.value, f"key_id {key_id} é de {declarada.papel}")
        try:
            assinatura = self.cofre.assinar(token, chave, confianca.digest_base64url(manifesto))
        except CofreIndisponivel as exc:
            return recusar(dominio.COFRE_INDISPONIVEL, None, f"assinar: {exc.detalhe}")
        # A conferência é com a chave DECLARADA (a da raiz), não com a que o cofre disse ter.
        if not confianca.assinatura_confere(declarada.chave_publica, manifesto, assinatura):
            return recusar(dominio.ASSINATURA_INVALIDA, Recusa.ASSINATURA_INVALIDA.value, "não confere com a chave declarada")
        try:
            envelope = confianca.montar_envelope(manifesto, [{"key_id": key_id, "assinatura": assinatura}])
            confianca.verificar_manifesto(envelope, declaracao)
        except PublicacaoRecusada as exc:
            return recusar(dominio.ASSINATURA_INVALIDA, exc.codigo.value, exc.detalhe)

        self.repo.criar_publicacao(id=f"pub_{uuid4().hex[:24]}", version_id=versao.id, package_id=versao.pacote.id,
                                   tipo=manifesto["tipo"], chave=manifesto["chave"], versao=manifesto["versao"],
                                   envelope=envelope, manifesto_sha256=pedido.manifesto_sha256, key_id=key_id,
                                   declaracao_sequencia=declaracao.sequencia, pedido_id=pedido.id, assinada_por=user_id,
                                   oid=oid, agora=agora)
        self.repo.marcar_pacote_assinado(versao.pacote.id, assinatura=assinatura, key_id=key_id)
        if gravar_envio is not None:
            gravar_envio(python)
        self._fechar_pedido(pedido, "assinada", None, None, oid)
        self._auditar("publicacao.versao_assinada", user_id, versao.id, ip, user_agent,
                      {"pedido": pedido.id, "automacao": versao.automation_key, "versao": versao.versao, "key_id": key_id,
                       "hash_do_manifesto": pedido.manifesto_sha256, "declaracao": declaracao.sequencia, "oid": oid})
        if versao.status != "published":
            try:
                self._publicar(versao.automation_id, versao.id, user_id)  # faz o commit de tudo
            except CatalogError as exc:
                if self.transacao is not None:
                    self.transacao.rollback()
                pedido = self.repo.pedido(pedido.id, travar=True)
                return recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200])
        return ResultadoDaAssinatura(versao.automation_id, versao.id)

    def _fechar_pedido(self, pedido: Any, resultado: str, motivo: str | None, codigo: str | None, oid: str | None) -> None:
        """Marca como terminou. Um pedido que já terminou (ex.: a mesma volta da Microsoft de novo) fica como estava."""
        if pedido.resultado is not None:
            return
        pedido.usado_em = pedido.usado_em or self._agora()
        pedido.resultado, pedido.motivo, pedido.codigo = resultado, motivo, codigo
        pedido.conta_microsoft_oid = oid or pedido.conta_microsoft_oid
        self.repo.salvar()

    # -- assinada no PC -------------------------------------------------------------------------------
    def receber_assinatura(self, version_id: int, conteudo: bytes, user_id: int, ip: str | None = None,
                           user_agent: str | None = None, *, origem: str = "pc") -> dict[str, Any]:
        """O ``manifesto-assinado.json`` feito no PC (``tools/publicacao assinar-automacao``). Confere a cadeia
        inteira contra o pedido guardado e grava como o caminho do Key Vault. Recusa com
        ``PublicacaoRecusadaNoPortal`` (422, ``motivo`` fixo e o ``codigo`` do contrato quando há)."""
        agora = self._agora()
        versao = self.repo.versao(version_id)
        if versao is None:
            raise PublicacaoRecusadaNoPortal("Versão não encontrada.", 404)

        def recusar(motivo: str, codigo: str | None, detalhe: str, mensagem: str | None = None,
                    pedido_id: str | None = None) -> PublicacaoRecusadaNoPortal:
            self._auditar("publicacao.assinatura_recusada", user_id, version_id, ip, user_agent,
                          {"pedido": pedido_id, "motivo": motivo, "codigo": codigo, "detalhe": detalhe[:300], "origem": origem})
            return PublicacaoRecusadaNoPortal(mensagem or dominio.TEXTOS[motivo], 422, codigo or motivo.upper(), motivo)

        # A cadeia: raiz do repositório e declaração vigente (com chave de conteúdo).
        if self._raiz() is None:
            raise recusar(dominio.RAIZ_NAO_CRIADA, Recusa.RAIZ_INVALIDA.value, "raiz não criada")
        declaracao, codigo, detalhe = self._declaracao()
        if declaracao is None:
            raise recusar(dominio.DECLARACAO_INVALIDA, codigo, detalhe or "")
        # O envelope: forma, chave declarada, papel conteudo, assinatura e versão mínima.
        try:
            verificado = confianca.verificar_manifesto(conteudo, declaracao)
        except PublicacaoRecusada as exc:
            raise recusar(dominio.ENVELOPE_INVALIDO, exc.codigo.value, exc.detalhe,
                          f"{dominio.TEXTOS[dominio.ENVELOPE_INVALIDO]} ({_MENSAGEM_DO_ENVELOPE.get(exc.codigo, exc.codigo.value)})") from None
        # O manifesto é o de um pedido desta versão, ainda aberto: nada além do que a tela mostrou.
        pedido = self.repo.pedido_pelo_hash(version_id, verificado.digest_hex, travar=True)
        if (pedido is None or pedido.resultado is not None or pedido.usado_em is not None or pedido.expira_em <= agora
                or confianca.digest(pedido.manifesto).hex() != pedido.manifesto_sha256):
            raise recusar(dominio.PEDIDO_INVALIDO, None, "nenhum pedido aberto desta versão com este manifesto",
                          pedido_id=pedido.id if pedido is not None else None)
        manifesto = pedido.manifesto
        assinada = self.repo.publicacao_da_versao(versao.id) is not None
        if (not dominio.pode_assinar(self._estado(versao, assinada), versao.status) or versao.versao != manifesto.get("versao")
                or versao.pacote is None or (versao.pacote.sha256 or "").lower() != manifesto["pacote"]["sha256"]
                or versao.pacote.tamanho != manifesto["pacote"]["tamanho"]):
            raise recusar(dominio.VERSAO_MUDOU, None, "a versão ou o pacote mudou depois do pedido", pedido_id=pedido.id)
        # O pacote guardado, byte a byte (tamanho, SHA-256 e cada arquivo do ZIP), como o Agent vai conferir.
        try:
            arquivo = self._ler_pacote(versao.pacote.bucket, versao.pacote.object_key) if versao.pacote.object_key else None
            if arquivo is None:
                raise OSError("pacote fora do armazenamento")
            confianca.verificar_pacote(verificado, arquivo)
        except PublicacaoRecusada as exc:
            raise recusar(dominio.VERSAO_MUDOU, exc.codigo.value, exc.detalhe, pedido_id=pedido.id) from None
        except (OSError, ValueError) as exc:
            raise recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200], pedido_id=pedido.id) from None
        try:
            self._conferir_publicavel(versao.automation_id, versao.id)
        except CatalogError as exc:
            raise recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200], pedido_id=pedido.id) from None

        envelope = confianca.ler_json(conteudo)
        assinatura = next(a["assinatura"] for a in envelope["assinaturas"] if a["key_id"] == verificado.assinado_por)
        self.repo.criar_publicacao(id=f"pub_{uuid4().hex[:24]}", version_id=versao.id, package_id=versao.pacote.id,
                                   tipo=manifesto["tipo"], chave=manifesto["chave"], versao=manifesto["versao"],
                                   envelope=envelope, manifesto_sha256=pedido.manifesto_sha256, key_id=verificado.assinado_por,
                                   declaracao_sequencia=declaracao.sequencia, pedido_id=pedido.id, assinada_por=user_id,
                                   oid=None, agora=agora)
        self.repo.marcar_pacote_assinado(versao.pacote.id, assinatura=assinatura, key_id=verificado.assinado_por)
        self._fechar_pedido(pedido, "assinada", None, None, None)
        self._auditar("publicacao.versao_assinada", user_id, versao.id, ip, user_agent,
                      {"pedido": pedido.id, "automacao": versao.automation_key, "versao": versao.versao,
                       "key_id": verificado.assinado_por, "hash_do_manifesto": pedido.manifesto_sha256,
                       "declaracao": declaracao.sequencia, "origem": origem})
        if versao.status != "published":
            try:
                self._publicar(versao.automation_id, versao.id, user_id)  # faz o commit de tudo
            except CatalogError as exc:
                if self.transacao is not None:
                    self.transacao.rollback()
                raise recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200]) from None
        return {"situacao": "assinada", "automation_id": versao.automation_id, "versao_id": versao.id,
                "key_id": verificado.assinado_por, "hash_do_manifesto": pedido.manifesto_sha256}

    # -- declaração de chaves --------------------------------------------------------------------------
    def assinar_no_portal(self, version_ids: list[int], senha: str, user_id: int, ip: str | None = None,
                          user_agent: str | None = None, *, pedidos: dict[int, str] | None = None) -> dict[str, Any]:
        """Agent 0.5.0 (ADR-066): assina um conjunto de versões com a chave de conteúdo do Portal e uma senha só.

        A senha abre a chave na memória uma vez; cada versão passa pelo mesmo caminho do envelope feito no PC (pedido,
        cadeia, pacote byte a byte, publicar), com ``origem: portal`` na auditoria. Uma versão recusada não impede as
        outras. A senha nunca é guardada, registrada nem devolvida; senha errada conta para o limite da pessoa.
        ``pedidos`` (versão → pedido): o pedido que a tela mostrou, para o hash conferido ser o assinado (o manifesto
        leva a hora da publicação; um pedido novo teria outro hash). Recusa com ``PublicacaoRecusadaNoPortal`` (antes de
        assinar qualquer versão)."""
        ids = list(dict.fromkeys(version_ids))
        if not ids or len(ids) > MAXIMO_DE_VERSOES_POR_ASSINATURA:
            raise PublicacaoRecusadaNoPortal(f"Escolha de 1 a {MAXIMO_DE_VERSOES_POR_ASSINATURA} versões para assinar.")
        chave = self._abrir_chave_do_portal(senha, user_id, ip, user_agent, {"versoes": ids})
        key_id = confianca.key_id(chave.public_key())
        resultados: list[dict[str, Any]] = []
        try:
            for version_id in ids:
                try:
                    manifesto = self._manifesto_do_pedido(version_id, (pedidos or {}).get(version_id), user_id, ip, user_agent)
                    envelope = {"manifesto": manifesto,
                                "assinaturas": [{"key_id": key_id, "alg": "ES256", "assinatura": confianca.assinar(chave, manifesto)}]}
                    conteudo = json.dumps(envelope, ensure_ascii=False).encode("utf-8")
                    resultado = self.receber_assinatura(version_id, conteudo, user_id, ip, user_agent, origem="portal")
                    resultados.append({"versao_id": version_id, "situacao": "assinada", **resultado})
                except PublicacaoRecusadaNoPortal as exc:
                    resultados.append({"versao_id": version_id, "situacao": "recusada", "erro": str(exc),
                                       "codigo": exc.codigo, "status": exc.status})
        finally:
            del chave  # a chave aberta não sai deste método
        assinadas = [r["versao_id"] for r in resultados if r["situacao"] == "assinada"]
        self._auditar("publicacao.assinada_no_portal", user_id, None, ip, user_agent,
                      {"key_id": key_id, "versoes": ids, "assinadas": assinadas})
        return {"key_id": key_id, "assinadas": len(assinadas), "recusadas": len(resultados) - len(assinadas),
                "versoes": resultados}

    def assinar_runtime_no_portal(self, montar: Callable[[], dict[str, Any]], gravar: Callable[[bytes], Any], alvo: dict[str, Any],
                                  senha: str, user_id: int, ip: str | None = None, user_agent: str | None = None) -> Any:
        """Agent 0.5.0 (ADR-068): assina o manifesto de um runtime preparado na área Runtimes, com a mesma chave, o
        mesmo limite de senhas e a mesma auditoria das automações. ``montar`` dá o manifesto (conferido com o
        preparo); ``gravar`` recebe o envelope e confere pela cadeia inteira (o que o Agent vai baixar)."""
        manifesto = montar()
        chave = self._abrir_chave_do_portal(senha, user_id, ip, user_agent, alvo)
        try:
            key_id = confianca.key_id(chave.public_key())
            envelope = {"manifesto": manifesto,
                        "assinaturas": [{"key_id": key_id, "alg": "ES256", "assinatura": confianca.assinar(chave, manifesto)}]}
        finally:
            del chave
        resultado = gravar(json.dumps(envelope, ensure_ascii=False, indent=2).encode("utf-8"))
        self._auditar("publicacao.runtime_assinado_no_portal", user_id, None, ip, user_agent,
                      {**alvo, "key_id": key_id, "sha256": manifesto["pacote"]["sha256"]})
        return resultado

    def _abrir_chave_do_portal(self, senha: str, user_id: int, ip: str | None, user_agent: str | None,
                               alvo: dict[str, Any]) -> Any:
        """A chave de conteúdo do Portal aberta na memória, ou a recusa (sem chave, bloqueio, fora da declaração,
        senha errada). Senha errada conta para o limite e vai para a auditoria com o alvo, nunca com a senha."""
        if self._chave_do_portal is None or not self._chave_do_portal.existe():
            raise PublicacaoRecusadaNoPortal("Este Portal não tem chave para assinar (PUBLICACAO_PASTA_DA_CHAVE).", 404,
                                             "SEM_CHAVE_NO_PORTAL")
        if self._tentativas.bloqueada(user_id):
            raise PublicacaoRecusadaNoPortal("Muitas senhas erradas seguidas. Espere 15 minutos e tente de novo.", 429,
                                             "MUITAS_TENTATIVAS")
        impedimento = self._impedimento_no_portal()
        if impedimento == "chave_indisponivel":
            raise PublicacaoRecusadaNoPortal("A chave de conteúdo do servidor está indisponível ou inválida.", 409,
                                             "SEM_CHAVE_NO_PORTAL")
        if impedimento is not None:
            self._exigir_cadeia()
            raise PublicacaoRecusadaNoPortal("A chave do Portal não está na declaração de chaves vigente: declare-a com a raiz.",
                                             409, Recusa.CHAVE_DESCONHECIDA.value)
        try:
            return self._chave_do_portal.abrir(senha)
        except SenhaDaChaveRecusada:
            self._tentativas.errou(user_id)
            self._auditar("publicacao.senha_recusada", user_id, None, ip, user_agent, alvo)
            raise PublicacaoRecusadaNoPortal("Senha incorreta.", 422, "SENHA_INCORRETA") from None
        except ChaveDoPortalIndisponivel as exc:
            raise PublicacaoRecusadaNoPortal(f"A chave do Portal não está utilizável: {exc}", 409, "SEM_CHAVE_NO_PORTAL") from None

    def _manifesto_do_pedido(self, version_id: int, pedido_id: str | None, user_id: int, ip: str | None,
                             user_agent: str | None) -> dict[str, Any]:
        """O manifesto do pedido que a tela mostrou (aberto, desta versão), ou de um pedido novo."""
        if pedido_id is None:
            return self.preparar(version_id, user_id, ip, user_agent, no_pc=True, origem="portal")["manifesto"]
        pedido = self.repo.pedido(pedido_id)
        if (pedido is None or pedido.automation_version_id != version_id or pedido.resultado is not None
                or pedido.usado_em is not None or pedido.expira_em <= self._agora()):
            raise PublicacaoRecusadaNoPortal("O pedido mostrado venceu ou já foi usado: abra a assinatura de novo.", 409,
                                             "PEDIDO_INVALIDO")
        return pedido.manifesto

    def preparar_declaracao(self, user_id: int, token: str, oid: str, ip: str | None = None,
                            user_agent: str | None = None) -> str:
        """Lê as duas chaves públicas do Key Vault e grava o pedido de declaração. Devolve o id."""
        self._exigir_ativa()
        try:
            agent = self.cofre.chave(token, self.config.chave_agent)
            conteudo = self.cofre.chave(token, self.config.chave_conteudo)
        except CofreIndisponivel as exc:
            self._auditar("publicacao.declaracao_recusada", user_id, None, ip, user_agent,
                          {"etapa": "preparar", "motivo": dominio.COFRE_INDISPONIVEL, "detalhe": exc.detalhe, "oid": oid})
            raise
        sequencia = self.repo.maior_sequencia() + 1
        try:
            documento = confianca.montar_pedido_de_declaracao(
                chaves=[{"papel": "agent", "chave_publica": agent.chave_publica, "descricao": f"Key Vault: {agent.nome}"},
                        {"papel": "conteudo", "chave_publica": conteudo.chave_publica, "descricao": f"Key Vault: {conteudo.nome}"}],
                sequencia=sequencia, gerado_em=self._agora(), validade_dias=365)
        except PublicacaoRecusada as exc:
            self._auditar("publicacao.declaracao_recusada", user_id, None, ip, user_agent,
                          {"etapa": "preparar", "motivo": "chaves_invalidas", "detalhe": exc.detalhe, "oid": oid})
            raise CofreIndisponivel(f"as chaves do cofre não servem: {exc.detalhe}") from exc
        pedido = self.repo.criar_pedido_de_declaracao(id=f"pdd_{uuid4().hex[:24]}", sequencia=sequencia, documento=documento,
                                                      criado_por=user_id, oid=oid, agora=self._agora())
        self._auditar("publicacao.declaracao_preparada", user_id, None, ip, user_agent,
                      {"pedido": pedido.id, "sequencia": sequencia, "chaves": [c["key_id"] for c in documento["chaves"]],
                       "oid": oid})
        return pedido.id

    def pedido_de_declaracao(self, pedido_id: str) -> dict[str, Any]:
        pedido = self.repo.pedido_de_declaracao(pedido_id)
        if pedido is None:
            raise PublicacaoRecusadaNoPortal("Pedido de declaração não encontrado.", 404)
        return pedido.documento

    def receber_declaracao(self, conteudo: bytes, user_id: int, ip: str | None = None,
                           user_agent: str | None = None) -> dict[str, Any]:
        """A ``declaracao.json`` assinada pela ferramenta da raiz. Só vale conferida contra a raiz do
        repositório e com sequência maior que a vigente (a mesma declaração de novo: nada muda)."""
        def recusar(codigo: str, detalhe: str, mensagem: str, status: int = 422) -> PublicacaoRecusadaNoPortal:
            self._auditar("publicacao.declaracao_recusada", user_id, None, ip, user_agent,
                          {"etapa": "receber", "codigo": codigo, "detalhe": detalhe[:300]})
            return PublicacaoRecusadaNoPortal(mensagem, status, codigo)

        raiz = self._raiz()
        if raiz is None:
            raise recusar(Recusa.RAIZ_INVALIDA.value, "raiz não criada", dominio.TEXTOS[dominio.RAIZ_NAO_CRIADA], 409)
        maior = self.repo.maior_sequencia()
        try:
            verificada = confianca.verificar_declaracao(conteudo, raiz=raiz, agora=self._agora(), sequencia_vista=maior)
        except PublicacaoRecusada as exc:
            raise recusar(exc.codigo.value, exc.detalhe, _MENSAGEM_DA_DECLARACAO.get(exc.codigo, exc.detalhe)) from None
        texto = bytes(conteudo).decode("utf-8")
        if verificada.sequencia == maior:
            vigente = self.repo.declaracao_vigente()
            if vigente is not None and confianca.canonicalizar(confianca.ler_json(vigente.documento, limite=confianca.LIMITE_DECLARACAO)) \
                    == confianca.canonicalizar(verificada.documento):
                return {"situacao": "ja_valia", "sequencia": verificada.sequencia, "valida_ate": _iso(verificada.valida_ate)}
            raise recusar(Recusa.DECLARACAO_ANTIGA.value, f"sequência {verificada.sequencia} igual à vigente",
                          _MENSAGEM_DA_DECLARACAO[Recusa.DECLARACAO_ANTIGA])
        chaves = [{"key_id": c.key_id, "papel": c.papel} for c in verificada.chaves.values()]
        self.repo.criar_declaracao(id=f"dcl_{uuid4().hex[:24]}", sequencia=verificada.sequencia,
                                   emitida_em=verificada.emitida_em, valida_ate=verificada.valida_ate,
                                   raiz_key_id=verificada.raiz_key_id, documento=texto,
                                   documento_sha256=hashlib.sha256(bytes(conteudo)).hexdigest(), chaves=chaves,
                                   enviada_por=user_id, agora=self._agora())
        self._declaracao_lida = None
        self._auditar("publicacao.declaracao_recebida", user_id, None, ip, user_agent,
                      {"sequencia": verificada.sequencia, "valida_ate": _iso(verificada.valida_ate), "chaves": chaves,
                       "raiz": verificada.raiz_key_id})
        return {"situacao": "recebida", "sequencia": verificada.sequencia, "valida_ate": _iso(verificada.valida_ate),
                "chaves": chaves}

    # -- a assinatura configurada pela janela da máquina (ADR-043) -----------------------------------------
    def situacao_para_a_janela(self) -> dict[str, Any]:
        """O que a janela precisa para decidir se já dá para assinar ou se configura antes (só dados públicos): a raiz,
        a declaração vigente (com as chaves públicas, para a próxima manter as que já valem) e a próxima sequência."""
        raiz = self._raiz()
        try:
            raiz_key_id = confianca.key_id(raiz) if raiz else None
        except ValueError:
            raiz_key_id = None
        vigente = self.repo.declaracao_vigente()
        declaracao, codigo, _ = self._declaracao()
        resumo = None
        if vigente is not None:
            documento = confianca.ler_json(vigente.documento, limite=confianca.LIMITE_DECLARACAO)
            resumo = {"sequencia": vigente.sequencia, "valida_ate": _iso(vigente.valida_ate),
                      "dias_restantes": max((vigente.valida_ate - self._agora()).days, 0),
                      "valida": declaracao is not None, "codigo": codigo,
                      "raiz_key_id": documento["assinatura"]["key_id"],
                      "chaves": [{"key_id": c["key_id"], "papel": c["papel"], "chave_publica": c["chave_publica"]}
                                 for c in documento["declaracao"]["chaves"]]}
        return {"raiz": {"key_id": raiz_key_id, "pem": raiz} if raiz_key_id else None, "declaracao": resumo,
                "proxima_sequencia": self.repo.maior_sequencia() + 1}

    def configurar_pela_janela(self, raiz_pem: str | None, conteudo: bytes, user_id: int, ip: str | None = None,
                               user_agent: str | None = None) -> dict[str, Any]:
        """A primeira configuração (ou a renovação) feita na janela com uma senha só: sem raiz no Portal, a raiz que a
        janela criou passa a valer, mas só depois de conferir que a declaração enviada é dela (confiança no primeiro
        uso, só para administrador). Com raiz, ela não muda: a declaração segue o caminho de sempre."""
        atual = self._raiz()
        if atual is None:
            def recusar(detalhe: str, mensagem: str, status: int = 422) -> PublicacaoRecusadaNoPortal:
                self._auditar("publicacao.raiz_recusada", user_id, None, ip, user_agent, {"detalhe": detalhe[:300]})
                return PublicacaoRecusadaNoPortal(mensagem, status, Recusa.RAIZ_INVALIDA.value)

            try:
                raiz_key_id = confianca.key_id(confianca.carregar_chave_publica(raiz_pem or ""))
                confianca.verificar_declaracao(conteudo, raiz=raiz_pem, agora=self._agora(),
                                               sequencia_vista=self.repo.maior_sequencia())
            except ValueError as exc:
                raise recusar(str(exc), "A raiz enviada não é uma chave ECDSA P-256.") from None
            except PublicacaoRecusada as exc:
                raise recusar(exc.detalhe, "A declaração enviada não confere com a raiz enviada.") from None
            try:
                self._gravar_raiz(raiz_pem or "")
            except (ValueError, OSError) as exc:
                raise recusar(str(exc), "Não deu para gravar a raiz no Portal (outra raiz chegou antes?).", 409) from None
            self._declaracao_lida = None
            self._auditar("publicacao.raiz_criada", user_id, None, ip, user_agent,
                          {"raiz": raiz_key_id, "origem": "janela da máquina"})
        elif raiz_pem:
            try:
                mesma = confianca.key_id(confianca.carregar_chave_publica(raiz_pem)) == confianca.key_id(atual)
            except ValueError:
                mesma = False
            if not mesma:
                raise PublicacaoRecusadaNoPortal("O Portal já tem outra raiz: a deste PC não vale aqui.", 409,
                                                 Recusa.RAIZ_INVALIDA.value)
        return self.receber_declaracao(conteudo, user_id, ip, user_agent)

    # -- situação (Configurações > Publicação) ----------------------------------------------------------
    def situacao(self) -> dict[str, Any]:
        raiz = self._raiz()
        try:
            raiz_key_id = confianca.key_id(raiz) if raiz else None
        except ValueError:
            raiz_key_id = None
        vigente = self.repo.declaracao_vigente()
        declaracao, codigo, detalhe = self._declaracao()
        agora = self._agora()
        return {
            "configurada": self.config.ativa,
            "assinar_no_pc": self.pronta_no_pc(),
            "faltando": list(self.config.faltando),
            "cofre": self.config.cofre or None,
            "chaves_do_cofre": {"agent": self.config.chave_agent or None, "conteudo": self.config.chave_conteudo or None},
            "raiz": {"criada": raiz is not None, "key_id": raiz_key_id},
            "declaracao": None if vigente is None else {
                "sequencia": vigente.sequencia, "emitida_em": _iso(vigente.emitida_em), "valida_ate": _iso(vigente.valida_ate),
                "dias_restantes": max((vigente.valida_ate - agora).days, 0), "valida": declaracao is not None,
                "codigo": codigo, "detalhe": detalhe, "chaves": vigente.chaves, "enviada_em": _iso(vigente.enviada_em),
            },
            "declaracao_codigo": codigo,
            "declaracoes": self.repo.declaracoes(20),
            "pedidos_de_declaracao": self.repo.pedidos_de_declaracao(10),
            "assinaturas": self.repo.ultimas_assinaturas(30),
        }

    # -- o que vai ao Agent ----------------------------------------------------------------------------
    def conferir_versao(self, version_id: int) -> str | None:
        """``None`` se a versão pode ir ao Agent (envelope válido pela cadeia e o pacote registrado igual
        ao do manifesto); senão, o código. Os bytes do pacote são conferidos no gateway, ao servir. Pasta
        (Fase 5c): sem pacote; os arquivos o Agent confere na pasta da máquina, antes de rodar."""
        publicacao = self.repo.publicacao_da_versao(version_id)
        if publicacao is None:
            return dominio.SEM_ENVELOPE
        declaracao, codigo, _ = self._declaracao()
        if declaracao is None:
            return codigo
        try:
            manifesto = confianca.verificar_manifesto(publicacao.envelope, declaracao)
        except PublicacaoRecusada as exc:
            return exc.codigo.value
        if manifesto.tipo == TIPO_PASTA:
            return None if publicacao.package_id is None else Recusa.MANIFESTO_INVALIDO.value
        pacote = self.repo.pacote(publicacao.package_id)
        if pacote is None or pacote.tamanho != manifesto.pacote_tamanho:
            return Recusa.TAMANHO_DIFERENTE.value
        if (pacote.sha256 or "").lower() != manifesto.pacote_sha256:
            return Recusa.HASH_DIFERENTE.value
        return None

    # -- pasta local assinada na janela da máquina (Fase 5c) ------------------------------------------
    def preparar_pasta(self, version_id: int, manifesto: dict[str, Any], user_id: int, ip: str | None = None,
                       user_agent: str | None = None) -> dict[str, Any]:
        """O pedido de assinatura da versão de pasta (o manifesto já montado com os arquivos e a entrada), válido 24 h.
        A janela confere o manifesto com a pasta antes de assinar; aqui só a cadeia (raiz e declaração com chave de
        conteúdo) e o pedido."""
        declaracao = self._exigir_cadeia()
        agora = self._agora()
        resumo = confianca.digest(manifesto).hex()
        pedido = self.repo.criar_pedido(id=f"pas_{uuid4().hex[:24]}", version_id=version_id, manifesto=manifesto,
                                        manifesto_sha256=resumo, criado_por=user_id, agora=agora,
                                        expira_em=agora + dominio.PEDIDO_NO_PC_VALE, ip=ip)
        self._auditar("publicacao.pedido_criado", user_id, version_id, ip, user_agent,
                      {"pedido": pedido.id, "automacao": manifesto["chave"], "versao": manifesto["versao"],
                       "hash_do_manifesto": resumo, "origem": "janela", "tipo": TIPO_PASTA,
                       "arquivos": len(manifesto["arquivos"])})
        return {"pedido": pedido.id, "expira_em": _iso(pedido.expira_em), "versao_id": version_id, "manifesto": manifesto,
                "hash_do_manifesto": resumo, "chaves_declaradas": [c.key_id for c in declaracao.chaves_do_papel("conteudo")],
                "declaracao": declaracao.sequencia}

    def receber_assinatura_da_pasta(self, version_id: int, conteudo: bytes, user_id: int, ip: str | None = None,
                                    user_agent: str | None = None) -> dict[str, Any]:
        """O envelope que a janela assinou: a mesma conferência do PC (cadeia inteira, pedido aberto desta versão com
        este manifesto), sem pacote. Grava a publicação e publica a versão: o Portal passa a poder acionar a pasta."""
        agora = self._agora()
        versao = self.repo.versao(version_id)
        if versao is None:
            raise PublicacaoRecusadaNoPortal("Versão não encontrada.", 404)

        def recusar(motivo: str, codigo: str | None, detalhe: str, mensagem: str | None = None,
                    pedido_id: str | None = None) -> PublicacaoRecusadaNoPortal:
            self._auditar("publicacao.assinatura_recusada", user_id, version_id, ip, user_agent,
                          {"pedido": pedido_id, "motivo": motivo, "codigo": codigo, "detalhe": detalhe[:300], "origem": "janela"})
            return PublicacaoRecusadaNoPortal(mensagem or dominio.TEXTOS[motivo], 422, codigo or motivo.upper(), motivo)

        if self._raiz() is None:
            raise recusar(dominio.RAIZ_NAO_CRIADA, Recusa.RAIZ_INVALIDA.value, "raiz não criada")
        declaracao, codigo, detalhe = self._declaracao()
        if declaracao is None:
            raise recusar(dominio.DECLARACAO_INVALIDA, codigo, detalhe or "")
        try:
            verificado = confianca.verificar_manifesto(conteudo, declaracao)
        except PublicacaoRecusada as exc:
            raise recusar(dominio.ENVELOPE_INVALIDO, exc.codigo.value, exc.detalhe,
                          f"{dominio.TEXTOS[dominio.ENVELOPE_INVALIDO]} ({_MENSAGEM_DO_ENVELOPE.get(exc.codigo, exc.codigo.value)})") from None
        pedido = self.repo.pedido_pelo_hash(version_id, verificado.digest_hex, travar=True)
        if (pedido is None or pedido.resultado is not None or pedido.usado_em is not None or pedido.expira_em <= agora
                or confianca.digest(pedido.manifesto).hex() != pedido.manifesto_sha256):
            raise recusar(dominio.PEDIDO_INVALIDO, None, "nenhum pedido aberto desta versão com este manifesto",
                          pedido_id=pedido.id if pedido is not None else None)
        manifesto = pedido.manifesto
        if verificado.tipo != TIPO_PASTA or versao.versao != manifesto.get("versao") or self.repo.publicacao_da_versao(versao.id) is not None:
            raise recusar(dominio.VERSAO_MUDOU, None, "a versão mudou depois do pedido ou já está assinada", pedido_id=pedido.id)
        envelope = confianca.ler_json(conteudo)
        self.repo.criar_publicacao(id=f"pub_{uuid4().hex[:24]}", version_id=versao.id, package_id=None,
                                   tipo=TIPO_PASTA, chave=manifesto["chave"], versao=manifesto["versao"],
                                   envelope=envelope, manifesto_sha256=pedido.manifesto_sha256, key_id=verificado.assinado_por,
                                   declaracao_sequencia=declaracao.sequencia, pedido_id=pedido.id, assinada_por=user_id,
                                   oid=None, agora=agora)
        self._fechar_pedido(pedido, "assinada", None, None, None)
        self._auditar("publicacao.versao_assinada", user_id, versao.id, ip, user_agent,
                      {"pedido": pedido.id, "automacao": versao.automation_key, "versao": versao.versao, "tipo": TIPO_PASTA,
                       "key_id": verificado.assinado_por, "hash_do_manifesto": pedido.manifesto_sha256,
                       "declaracao": declaracao.sequencia, "origem": "janela"})
        if versao.status != "published":
            try:
                self._publicar(versao.automation_id, versao.id, user_id)  # faz o commit de tudo
            except CatalogError as exc:
                if self.transacao is not None:
                    self.transacao.rollback()
                raise recusar(dominio.NAO_PUBLICAVEL, None, str(exc)[:200]) from None
        return {"situacao": "assinada", "automation_id": versao.automation_id, "versao_id": versao.id, "versao": versao.versao,
                "key_id": verificado.assinado_por, "hash_do_manifesto": pedido.manifesto_sha256}

    def envelope_da_pasta(self, version_id: int) -> dict[str, Any] | None:
        """O envelope assinado da versão de pasta (o Agent confere a cadeia e, na pasta, cada arquivo)."""
        publicacao = self.repo.publicacao_da_versao(version_id)
        return publicacao.envelope if publicacao is not None and publicacao.tipo == TIPO_PASTA else None

    def para_o_agent(self, package_id: str) -> tuple[dict[str, Any] | None, str | None, int]:
        """(envelope do pacote, texto da declaração vigente, sequência dela)."""
        publicacao = self.repo.publicacao_do_pacote(package_id)
        vigente = self.repo.declaracao_vigente()
        return (publicacao.envelope if publicacao else None, vigente.documento if vigente else None,
                vigente.sequencia if vigente else 0)

    def declaracao_vigente(self) -> str | None:
        vigente = self.repo.declaracao_vigente()
        return vigente.documento if vigente else None

    def declaracao_e_sequencia(self) -> tuple[str | None, int]:
        """O texto da declaração vigente e a sequência dela (o Fleet confere as versões do Portal Biason com ela)."""
        vigente = self.repo.declaracao_vigente()
        return (vigente.documento, vigente.sequencia) if vigente else (None, 0)

    # -- apoio ----------------------------------------------------------------------------------------
    def _auditar(self, acao: str, user_id: int | None, version_id: int | None, ip: str | None, user_agent: str | None,
                 dados: dict[str, Any]) -> None:
        self.auditoria.append(AuditEvent(
            id=f"aud_{uuid4().hex}", actor_type="user", actor_id=str(user_id) if user_id is not None else None, action=acao,
            resource_type="automation_version" if version_id is not None else "publicacao",
            resource_id=str(version_id) if version_id is not None else "declaracao",
            metadata={k: v for k, v in dados.items() if v is not None}, ip=ip, user_agent=user_agent,
            occurred_at=self._agora()))


_MENSAGEM_DO_ENVELOPE = {
    Recusa.MANIFESTO_INVALIDO: "o arquivo não é um manifesto assinado no formato do contrato",
    Recusa.CHAVE_DESCONHECIDA: "assinado por uma chave que a declaração vigente não traz",
    Recusa.PAPEL_ERRADO: "a chave que assinou não é de conteúdo",
    Recusa.ASSINATURA_INVALIDA: "a assinatura não confere com o manifesto",
    Recusa.ABAIXO_DO_PISO: "versão abaixo da mínima",
}

_MENSAGEM_DA_DECLARACAO = {
    Recusa.MANIFESTO_INVALIDO: "O arquivo não é uma declaração de chaves no formato do contrato.",
    Recusa.RAIZ_INVALIDA: "A declaração não foi assinada pela raiz deste Portal (contracts/release/v1/raiz/raiz.pem).",
    Recusa.DECLARACAO_VENCIDA: "A declaração já venceu.",
    Recusa.DECLARACAO_ANTIGA: "A sequência desta declaração não é maior que a da declaração vigente.",
}
