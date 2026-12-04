"""Cadastro e identidade do Agent (seção 6 do plano do Agent; Fase 1, Pacote B).

Fluxo:

1. a máquina gera um par de chaves e pede o cadastro com a chave pública e o código de
   conferência (derivado da chave). O pedido fica pendente por 7 dias;
2. o administrador confere o código que a máquina mostra, digita esse código, escolhe ou cria a
   máquina e aprova (ou recusa). A aprovação liga o Agent à máquina (``agents.machine_id``);
3. a cada conexão, a máquina troca um desafio assinado por uma sessão de 10 minutos presa à
   instância. Pendente, recusado, em quarentena ou revogado recebem só o status;
4. quarentena e revogar cortam as sessões na hora e avisam o gateway, que derruba a conexão.

Toda recusa de credencial vira 401 sem motivo para fora; o motivo vai para a auditoria.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

from modules.fleet.application.dto import AgentDTO
from modules.fleet.application.use_cases._shared import default_configuration
from modules.fleet.domain.identidade import (
    APROVADA,
    DURACAO_SESSAO,
    FORMATO_CODIGO_CONFERENCIA,
    FRACA,
    JANELA_DUPLICADA,
    PEDIDO_APROVADO,
    PEDIDO_PENDENTE,
    PEDIDO_RECUSADO,
    PEDIDO_VENCIDO,
    QUARENTENA,
    REVOGADA,
    VALIDADE_DESAFIO,
    VALIDADE_PEDIDO,
    TransicaoInvalida,
    agent_id_valido,
    agent_recebe_sessao,
    codigo_de_conferencia,
    codigos_iguais,
    forca_da_identidade,
    hash_de,
    instancia_valida,
    instancia_voltou,
    mensagem_assinada_do_agent,
    transicao_do_agent,
)
from modules.fleet.domain.maquina import CAMPOS, CampoDaMaquinaInvalido, campos_da_maquina
from modules.fleet.domain.value_objects import generate_agent_id
from modules.governance.domain.audit import AuditEvent

LIMITE_DE_PEDIDOS_POR_IP = 5
JANELA_DOS_PEDIDOS_POR_IP = timedelta(hours=1)
RECENTES = timedelta(days=30)
TAMANHO_DO_MOTIVO = 500

# No protocolo do Agent (inglês); no Portal, português.
STATUS_NO_PROTOCOLO = {PEDIDO_PENDENTE: "pending", APROVADA: "approved", PEDIDO_RECUSADO: "refused",
                       QUARENTENA: "quarantined", REVOGADA: "revoked"}
FORCA_NO_PROTOCOLO = {"forte": "strong", "fraca": "weak"}

# Ação do administrador -> ação da transição e nome na auditoria.
ACOES_DO_ADMINISTRADOR = {
    "quarentena": ("quarentena", "agent.identidade.quarentena"),
    "revogar": ("revogar", "agent.identidade.revogada"),
    "reaprovar": ("aprovar", "agent.identidade.reaprovada"),
}


class Recusado(Exception):
    """Credencial recusada (desafio, sessão, assinatura). Para fora: 401 sem motivo."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class AgentDesabilitado(Exception):
    """Agent aprovado mas desabilitado no Portal: sem sessão até alguém habilitar. Para fora: 403 AGENT_DISABLED (o Agent
    novo mostra "Desabilitado no Portal" e espera; o antigo trata como recusa e espera 15 min, sem laço)."""


class PedidoInvalido(ValueError):
    """Corpo mal formado: 422 dizendo o campo (não é segredo)."""


class PedidoRecusado(Exception):
    """Pedido de cadastro recusado por regra (chave já cadastrada): 422 sem motivo para fora."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class LimiteAtingido(Exception):
    """Pedidos demais (por IP ou pendentes): 429 sem motivo para fora."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class CodigoErrado(ValueError):
    """O administrador digitou um código que não é o da máquina: 422."""


class Conflito(Exception):
    """O estado não permite (pedido já decidido, máquina com Agent, limite de Agents): 409."""


class NaoEncontrado(LookupError):
    pass


@dataclass(frozen=True)
class AgentAutenticado:
    """Quem está do outro lado de uma rota do Agent: o Agent e a instância presos à sessão."""

    agent_id: str
    agent_instance_id: str
    machine_id: str | None
    sessao_id: str
    sessao_expira_em: datetime
    identidade: str  # forte | fraca


@dataclass(frozen=True)
class Corte:
    """Por que a conexão do Agent cai (``portal.disconnect``) e com que código de fechamento."""

    motivo: str  # revoked | quarantined | disabled | session_expired
    codigo: int  # 4001 identidade; 4010 sessão vencida sem sucessora


def _auditar(audit: Any, *, ator_tipo: str, ator: str | None, acao: str, recurso_tipo: str, recurso: str,
             agora: datetime, metadados: dict[str, Any] | None = None, antes: dict | None = None,
             depois: dict | None = None, ip: str | None = None, user_agent: str | None = None) -> None:
    audit.append(AuditEvent(id=f"aud_{uuid4().hex}", actor_type=ator_tipo, actor_id=ator, action=acao,
                            resource_type=recurso_tipo, resource_id=recurso, metadata=metadados or {},
                            before=antes, after=depois, ip=ip, user_agent=user_agent, occurred_at=agora))


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


def _texto(corpo: dict[str, Any], campo: str, maximo: int) -> str:
    valor = corpo.get(campo)
    if not isinstance(valor, str) or not valor.strip() or len(valor) > maximo:
        raise PedidoInvalido(f"{campo}: texto de 1 a {maximo} caracteres.")
    return valor.strip()


def _motivo(valor: Any) -> str | None:
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise PedidoInvalido("motivo: texto.")
    return valor.strip()[:TAMANHO_DO_MOTIVO] or None


def _pedido_usavel(pedido: Any, agora: datetime) -> bool:
    """Pedido que ainda responde ao desafio: pendente dentro do prazo, ou recusado (para saber)."""
    if pedido is None:
        return False
    if pedido.status == PEDIDO_PENDENTE:
        return pedido.expires_at > agora
    return pedido.status == PEDIDO_RECUSADO


def _resposta_do_pedido(pedido: Any) -> dict[str, Any]:
    return {"enrollment_id": pedido.id, "agent_id": pedido.agent_id, "status": STATUS_NO_PROTOCOLO[PEDIDO_PENDENTE],
            "verification_code": pedido.codigo_conferencia, "expires_at": _iso(pedido.expires_at)}


# ------------------------------------------------------------------------------- pedido


class PedirCadastro:
    """A máquina pede o cadastro. A entrada não dá acesso a nada: só cria um pedido pendente."""

    def __init__(self, store: Any, audit: Any, transaction: Any, chaves: Any, max_pendentes: Callable[[], int]) -> None:
        self.store, self.audit, self.transaction = store, audit, transaction
        self.chaves = chaves  # validar_chave_publica, chave_publica_der, sha256_da_chave
        self.max_pendentes = max_pendentes

    def execute(self, corpo: dict[str, Any], *, agora: datetime, ip: str | None = None,
                user_agent: str | None = None) -> tuple[dict[str, Any], bool]:
        """Devolve ``(resposta, criado)``. A mesma chave com pedido pendente recebe o mesmo pedido."""
        dados = _conferir_pedido(corpo)
        try:
            chave = self.chaves.validar_chave_publica(dados["public_key"])
        except ValueError as exc:
            raise PedidoInvalido(f"public_key: {exc}") from exc
        codigo = codigo_de_conferencia(self.chaves.chave_publica_der(chave))
        if codigo != dados["verification_code"]:
            raise PedidoInvalido("verification_code: não confere com a chave pública.")
        key_sha256 = self.chaves.sha256_da_chave(chave)

        self.store.travar_pedidos()
        self.store.vencer_pedidos(agora)
        if self.store.agent_da_chave(key_sha256) is not None:
            self._recusar("chave_de_agent_cadastrado", key_sha256, agora, ip, user_agent)
            raise PedidoRecusado("chave_de_agent_cadastrado")
        existente = self.store.pedido_pendente_da_chave(key_sha256)
        if existente is not None:
            self.transaction.commit()
            return _resposta_do_pedido(existente), False
        if self.store.pedidos_do_ip_desde(ip, agora - JANELA_DOS_PEDIDOS_POR_IP) >= LIMITE_DE_PEDIDOS_POR_IP:
            self._recusar("limite_de_pedidos_por_ip", key_sha256, agora, ip, user_agent)
            raise LimiteAtingido("limite_de_pedidos_por_ip")
        if self.store.pedidos_pendentes() >= self.max_pendentes():
            self._recusar("limite_de_pedidos_pendentes", key_sha256, agora, ip, user_agent)
            raise LimiteAtingido("limite_de_pedidos_pendentes")

        pedido = self.store.adicionar_pedido(
            id=f"aer_{uuid4().hex}", agent_id=generate_agent_id(), public_key=chave, key_sha256=key_sha256,
            codigo_conferencia=codigo, machine_name=dados["machine_name"], hostname=dados["hostname"],
            agent_version=dados["agent_version"], has_tpm=dados["has_tpm"], installation_id=dados["installation_id"],
            ip=ip, user_agent=(user_agent or "")[:255] or None, status=PEDIDO_PENDENTE, created_at=agora,
            expires_at=agora + VALIDADE_PEDIDO)
        _auditar(self.audit, ator_tipo="agent", ator=pedido.agent_id, acao="agent.cadastro.pedido",
                 recurso_tipo="agent_enrollment_request", recurso=pedido.id, agora=agora, ip=ip, user_agent=user_agent,
                 metadados={"nome_maquina": pedido.machine_name, "hostname": pedido.hostname,
                            "versao": pedido.agent_version, "tpm_declarado": pedido.has_tpm,
                            "codigo_conferencia": codigo})
        self.transaction.commit()
        return _resposta_do_pedido(pedido), True

    def _recusar(self, motivo: str, key_sha256: str, agora: datetime, ip: str | None, user_agent: str | None) -> None:
        _auditar(self.audit, ator_tipo="agent", ator=None, acao="agent.cadastro.pedido_recusado",
                 recurso_tipo="agent_enrollment_request", recurso="desconhecido", agora=agora, ip=ip,
                 user_agent=user_agent, metadados={"motivo": motivo, "chave_sha256": key_sha256})
        self.transaction.commit()


def _conferir_pedido(corpo: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(corpo.get("public_key"), str):
        raise PedidoInvalido("public_key: chave pública em PEM.")
    if not isinstance(corpo.get("has_tpm"), bool):
        raise PedidoInvalido("has_tpm: verdadeiro ou falso.")
    instalacao = corpo.get("installation_id")
    try:
        instalacao = str(uuid.UUID(instalacao)) if isinstance(instalacao, str) else None
    except ValueError:
        instalacao = None
    if instalacao is None:
        raise PedidoInvalido("installation_id: UUID.")
    codigo = corpo.get("verification_code")
    if not isinstance(codigo, str) or not FORMATO_CODIGO_CONFERENCIA.fullmatch(codigo):
        raise PedidoInvalido("verification_code: formato XXXXX-XXXXX (A-Z e 2-7).")
    return {"machine_name": _texto(corpo, "machine_name", 180), "hostname": _texto(corpo, "hostname", 180),
            "agent_version": _texto(corpo, "agent_version", 80), "public_key": corpo["public_key"],
            "has_tpm": corpo["has_tpm"], "installation_id": instalacao, "verification_code": codigo}


# ------------------------------------------------------------------------------- decisão


class ListarCadastros:
    def __init__(self, store: Any, transaction: Any) -> None:
        self.store, self.transaction = store, transaction

    def execute(self, *, todos: bool, agora: datetime) -> list[dict[str, Any]]:
        if self.store.vencer_pedidos(agora):
            self.transaction.commit()
        return self.store.listar_pedidos(todos=todos, recentes_desde=agora - RECENTES)


class AprovarCadastro:
    """Confere o código digitado, escolhe ou cria a máquina e aprova. Tudo numa transação."""

    def __init__(self, store: Any, maquinas: Any, agents: Any, configurations: Any, audit: Any, transaction: Any,
                 max_cadastrados: Callable[[], int]) -> None:
        self.store, self.maquinas, self.agents, self.configurations = store, maquinas, agents, configurations
        self.audit, self.transaction, self.max_cadastrados = audit, transaction, max_cadastrados

    def execute(self, pedido_id: str, corpo: dict[str, Any], *, por: str, agora: datetime) -> dict[str, Any]:
        destino = _destino_da_aprovacao(corpo)
        try:
            campos = campos_da_maquina({k: corpo[k] for k in CAMPOS if k in corpo})
        except CampoDaMaquinaInvalido as exc:
            raise PedidoInvalido(str(exc)) from exc
        if "tipo" not in campos:
            raise PedidoInvalido("tipo: escolha 'dedicada' ou 'pc_funcionario'.")

        pedido = self.store.pedido(pedido_id, travar=True)
        if pedido is None:
            raise NaoEncontrado("Pedido de cadastro não encontrado.")
        if pedido.status == PEDIDO_PENDENTE and pedido.expires_at <= agora:
            pedido.status, pedido.decided_at, pedido.motivo = PEDIDO_VENCIDO, agora, "vencido_sem_decisao"
            self.transaction.commit()
            raise Conflito("O pedido venceu. Peça para a máquina pedir o cadastro de novo.")
        if pedido.status != PEDIDO_PENDENTE:
            raise Conflito("Este pedido já foi decidido.")
        if not codigos_iguais(corpo.get("codigo_conferencia"), pedido.codigo_conferencia):
            _auditar(self.audit, ator_tipo="user", ator=por, acao="agent.cadastro.codigo_errado",
                     recurso_tipo="agent_enrollment_request", recurso=pedido.id, agora=agora,
                     metadados={"agent_id": pedido.agent_id})
            self.transaction.commit()
            raise CodigoErrado("O código de conferência não é o que a máquina mostra.")
        if self.store.agent_da_chave(pedido.key_sha256) is not None:
            raise Conflito("Esta chave já pertence a um Agent cadastrado.")
        limite = self.max_cadastrados()
        if self.store.agents_cadastrados() >= limite:
            raise Conflito(f"O limite de {limite} Agents cadastrados foi atingido. "
                           "Aumente em Governança > Limites ou revogue um Agent.")

        maquina, nova = self._maquina(destino, campos, por, agora)
        forca = forca_da_identidade(pedido.has_tpm)
        if self.agents.get(pedido.agent_id) is None:
            self.agents.add(AgentDTO(
                id=pedido.agent_id, name=pedido.machine_name, hostname=pedido.hostname, enabled=True,
                connectivity_status="offline", administrative_status="enabled", health_status="healthy",
                occupancy_status="idle", current_version=pedido.agent_version, desired_version=None,
                protocol_version=None, created_at=agora, updated_at=agora, last_seen_at=None, disabled_at=None))
        self.store.aprovar_identidade(pedido.agent_id, public_key=pedido.public_key, key_sha256=pedido.key_sha256,
                                      forca=forca, por=por, agora=agora)
        self.store.vincular_maquina(pedido.agent_id, maquina.id)
        if self.configurations.get(pedido.agent_id) is None:
            self.configurations.save(default_configuration(pedido.agent_id))
        pedido.status, pedido.decided_at, pedido.decided_by = PEDIDO_APROVADO, agora, por
        descricao = self.maquinas.descrever(maquina)
        _auditar(self.audit, ator_tipo="user", ator=por, acao="agent.cadastro.aprovado",
                 recurso_tipo="agent_enrollment_request", recurso=pedido.id, agora=agora,
                 antes={"status": PEDIDO_PENDENTE},
                 depois={"status": PEDIDO_APROVADO, "agent_id": pedido.agent_id, "machine_id": maquina.id,
                         "maquina_nova": nova, "tipo": descricao["tipo"], "identidade": forca})
        self.transaction.commit()
        return {"pedido_id": pedido.id, "agent_id": pedido.agent_id, "identidade": APROVADA, "forca": forca,
                "maquina": descricao, "maquina_nova": nova}

    def _maquina(self, destino: tuple[str, str], campos: dict[str, Any], por: str, agora: datetime) -> tuple[Any, bool]:
        tipo_destino, valor = destino
        if tipo_destino == "existente":
            maquina = self.maquinas.ativa_para_alterar(valor)
            if maquina is None:
                raise PedidoInvalido("maquina_id: máquina não encontrada ou inativa.")
            if self.store.maquina_tem_agent(maquina.id):
                raise Conflito("A máquina já tem um Agent. Revogue o Agent atual antes de aprovar outro.")
            self.maquinas.ajustar(maquina, campos)
            return maquina, False
        if self.maquinas.nome_em_uso(valor):
            raise Conflito("Já existe uma máquina com esse nome.")
        maquina = self.maquinas.adicionar(machine_id=f"mch_{uuid4().hex[:12]}", nome=valor, campos=campos)
        _auditar(self.audit, ator_tipo="user", ator=por, acao="maquina.cadastrada", recurso_tipo="machine",
                 recurso=maquina.id, agora=agora, depois={"nome": valor, "tipo": maquina.tipo, "via": "cadastro_do_agent"})
        return maquina, True


def _destino_da_aprovacao(corpo: dict[str, Any]) -> tuple[str, str]:
    maquina_id, nova = corpo.get("maquina_id"), corpo.get("nova_maquina")
    if (maquina_id is None) == (nova is None):
        raise PedidoInvalido("Informe maquina_id (máquina já cadastrada) ou nova_maquina, um dos dois.")
    if maquina_id is not None:
        if not isinstance(maquina_id, str) or not maquina_id.strip():
            raise PedidoInvalido("maquina_id: informe o id da máquina.")
        return "existente", maquina_id.strip()
    nome = nova.get("nome") if isinstance(nova, dict) else None
    if not isinstance(nome, str) or not 2 <= len(nome.strip()) <= 120:
        raise PedidoInvalido("nova_maquina.nome: de 2 a 120 caracteres.")
    return "nova", nome.strip()


class RecusarCadastro:
    def __init__(self, store: Any, audit: Any, transaction: Any) -> None:
        self.store, self.audit, self.transaction = store, audit, transaction

    def execute(self, pedido_id: str, *, motivo: Any, por: str, agora: datetime) -> dict[str, Any]:
        texto = _motivo(motivo)
        pedido = self.store.pedido(pedido_id, travar=True)
        if pedido is None:
            raise NaoEncontrado("Pedido de cadastro não encontrado.")
        if pedido.status != PEDIDO_PENDENTE:
            raise Conflito("Este pedido já foi decidido.")
        pedido.status, pedido.decided_at, pedido.decided_by, pedido.motivo = PEDIDO_RECUSADO, agora, por, texto
        _auditar(self.audit, ator_tipo="user", ator=por, acao="agent.cadastro.recusado",
                 recurso_tipo="agent_enrollment_request", recurso=pedido.id, agora=agora,
                 antes={"status": PEDIDO_PENDENTE}, depois={"status": PEDIDO_RECUSADO, "motivo": texto},
                 metadados={"agent_id": pedido.agent_id})
        self.transaction.commit()
        return {"pedido_id": pedido.id, "agent_id": pedido.agent_id, "status": PEDIDO_RECUSADO}


def _cortar_acesso(store: Any, commands: Any, agent_id: str, estado: str, agora: datetime) -> None:
    """Quarentena ou revogada: nenhuma sessão vale mais e nada da fila de comandos sai."""
    store.revogar_sessoes(agent_id, agora, f"agent_{estado}")
    commands.expire_pending_for_agent(agent_id, f"agent_{estado}")


def revogar_pela_maquina_apagada(store: Any, commands: Any, audit: Any, agent_id: str, *, por: str | None,
                                 agora: datetime) -> None:
    """A máquina do Agent foi apagada: o Agent é revogado junto (não existe Agent aprovado sem máquina).
    Grava sem commit; quem apaga a máquina faz o commit e avisa o gateway depois."""
    agente = store.agent(agent_id, travar=True)
    if agente is None or agente.identity_status == REVOGADA:
        return
    store.mudar_identidade(agent_id, REVOGADA, agora=agora, motivo="maquina_apagada", por=por)
    _cortar_acesso(store, commands, agent_id, REVOGADA, agora)
    _auditar(audit, ator_tipo="user", ator=por, acao="agent.identidade.revogada", recurso_tipo="agent",
             recurso=agent_id, agora=agora, antes={"identidade": agente.identity_status},
             depois={"identidade": REVOGADA, "motivo": "maquina_apagada"})


class MudarIdentidadeDoAgent:
    """Quarentena, revogar e aprovar de novo. Avisa o gateway depois de gravar (corta na hora)."""

    def __init__(self, store: Any, commands: Any, audit: Any, transaction: Any,
                 avisar: Callable[[str], None] | None = None) -> None:
        self.store, self.commands, self.audit, self.transaction = store, commands, audit, transaction
        self.avisar = avisar or (lambda _agent_id: None)

    def execute(self, agent_id: str, acao: str, *, por: str, agora: datetime, motivo: Any = None) -> dict[str, Any]:
        if acao not in ACOES_DO_ADMINISTRADOR:
            raise NaoEncontrado("Ação desconhecida.")
        texto = _motivo(motivo)
        agente = self.store.agent(agent_id, travar=True)
        if agente is None:
            raise NaoEncontrado("Agent não encontrado.")
        transicao_acao, acao_auditada = ACOES_DO_ADMINISTRADOR[acao]
        antes = agente.identity_status
        novo = transicao_do_agent(antes, transicao_acao, maquina=agente.machine_id)
        self.store.mudar_identidade(agent_id, novo, agora=agora, motivo=texto, por=por)
        if novo != APROVADA:
            _cortar_acesso(self.store, self.commands, agent_id, novo, agora)
        _auditar(self.audit, ator_tipo="user", ator=por, acao=acao_auditada, recurso_tipo="agent", recurso=agent_id,
                 agora=agora, antes={"identidade": antes}, depois={"identidade": novo, "motivo": texto})
        self.transaction.commit()
        self.avisar(agent_id)
        return {"agent_id": agent_id, "identidade": novo, "machine_id": agente.machine_id}


class ApagarAgentRevogado:
    """Tira da tela um Agent revogado (30/11/2026). A linha fica: histórico das execuções, auditoria e a chave daquela
    máquina continua recusada num cadastro novo. Só revogado: aprovado ou em quarentena tem de ser revogado antes."""

    def __init__(self, store: Any, audit: Any, transaction: Any) -> None:
        self.store, self.audit, self.transaction = store, audit, transaction

    def execute(self, agent_id: str, *, por: str, agora: datetime) -> dict[str, Any]:
        agente = self.store.agent(agent_id, travar=True)
        if agente is None or agente.apagado_em is not None:
            raise NaoEncontrado("Agent não encontrado.")
        if agente.identity_status != REVOGADA:
            raise Conflito("Só um Agent revogado pode ser apagado. Revogue em Máquinas antes.")
        self.store.apagar(agent_id, agora=agora, por=por)
        _auditar(self.audit, ator_tipo="user", ator=por, acao="agent.apagado", recurso_tipo="agent", recurso=agent_id,
                 agora=agora, antes={"nome": agente.name, "hostname": agente.hostname, "identidade": REVOGADA})
        self.transaction.commit()
        return {"agent_id": agent_id, "apagado": True}


# ------------------------------------------------------------------------------- conexão


class PedirDesafioDoAgent:
    def __init__(self, store: Any, transaction: Any) -> None:
        self.store, self.transaction = store, transaction

    def execute(self, corpo: dict[str, Any], *, agora: datetime) -> dict[str, Any]:
        agent_id, instancia = corpo.get("agent_id"), corpo.get("agent_instance_id")
        if not agent_id_valido(agent_id) or not instancia_valida(instancia):
            raise PedidoInvalido("agent_id e agent_instance_id: ids do Agent e da instância.")
        if self.store.agent(agent_id) is None and not _pedido_usavel(self.store.pedido_do_agent(agent_id), agora):
            raise Recusado("agent_desconhecido_ou_pedido_vencido")
        desafio_id, nonce = f"chl_{uuid4().hex}", secrets.token_urlsafe(32)
        expira = agora + VALIDADE_DESAFIO
        self.store.adicionar_desafio(id=desafio_id, agent_id=agent_id, agent_instance_id=instancia, nonce=nonce,
                                     created_at=agora, expires_at=expira)
        self.transaction.commit()
        return {"challenge_id": desafio_id, "nonce": nonce, "expires_at": _iso(expira)}


class AbrirSessaoDoAgent:
    """Desafio assinado vira sessão (só para o aprovado). Os outros recebem o status, sem token."""

    def __init__(self, store: Any, commands: Any, audit: Any, transaction: Any,
                 assinatura_confere: Callable[[str, bytes, str], bool],
                 avisar: Callable[[str], None] | None = None) -> None:
        self.store, self.commands, self.audit, self.transaction = store, commands, audit, transaction
        self.confere = assinatura_confere
        self.avisar = avisar or (lambda _agent_id: None)

    def execute(self, corpo: dict[str, Any], *, agora: datetime, ip: str | None = None) -> dict[str, Any]:
        agent_id, instancia = corpo.get("agent_id"), corpo.get("agent_instance_id")
        desafio_id, assinatura = corpo.get("challenge_id"), corpo.get("signature")
        if not agent_id_valido(agent_id) or not instancia_valida(instancia) or not isinstance(desafio_id, str) \
                or not isinstance(assinatura, str) or len(desafio_id) > 80 or len(assinatura) > 512:
            raise PedidoInvalido("agent_id, agent_instance_id, challenge_id e signature.")
        nonce = self.store.usar_desafio(desafio_id, agent_id, instancia, agora)
        if nonce is None:
            self._recusar(agent_id, "desafio_invalido_vencido_ou_usado", agora, ip)
        agente = self.store.agent(agent_id, travar=True)
        if agente is not None:
            chave, estado, forca = agente.public_key, agente.identity_status, agente.identity_strength or FRACA
        else:
            pedido = self.store.pedido_do_agent(agent_id)
            if not _pedido_usavel(pedido, agora):
                self._recusar(agent_id, "agent_desconhecido_ou_pedido_vencido", agora, ip)
            chave, estado, forca = pedido.public_key, pedido.status, forca_da_identidade(pedido.has_tpm)
        mensagem = mensagem_assinada_do_agent(agent_id, instancia, desafio_id, nonce)
        if not chave or not self.confere(chave, mensagem, assinatura):
            self._recusar(agent_id, "assinatura_invalida", agora, ip)

        resposta: dict[str, Any] = {"agent_id": agent_id, "identity": FORCA_NO_PROTOCOLO[forca]}
        if agente is not None and agente.machine_id:
            # Sem máquina (pedido pendente ou recusado), o campo não vai: o contrato não aceita null.
            resposta["machine_id"] = agente.machine_id
        if agente is None or not agent_recebe_sessao(estado):
            self.transaction.commit()  # o desafio foi usado
            return {**resposta, "status": STATUS_NO_PROTOCOLO[estado]}
        if not agente.enabled or agente.administrative_status == "disabled":
            # Sem token: a conexão seria recusada logo depois (agent_desligado) e o Agent tentaria de novo sem parar.
            self.transaction.commit()  # o desafio foi usado
            raise AgentDesabilitado(agent_id)
        if _duplicada(self.store, self.commands, self.audit, agente, instancia, agora):
            self.transaction.commit()
            self.avisar(agent_id)
            return {**resposta, "status": STATUS_NO_PROTOCOLO[QUARENTENA]}
        token = f"ast_{secrets.token_urlsafe(32)}"
        expira = agora + DURACAO_SESSAO
        self.store.adicionar_sessao(id=f"ase_{uuid4().hex}", agent_id=agent_id, agent_instance_id=instancia,
                                    token_hash=hash_de(token), created_at=agora, expires_at=expira)
        self.transaction.commit()
        return {**resposta, "status": STATUS_NO_PROTOCOLO[APROVADA], "token": token, "expires_at": _iso(expira)}

    def _recusar(self, agent_id: str, motivo: str, agora: datetime, ip: str | None) -> None:
        _auditar(self.audit, ator_tipo="agent", ator=agent_id, acao="agent.sessao.recusada", recurso_tipo="agent",
                 recurso=agent_id, agora=agora, ip=ip, metadados={"motivo": motivo})
        self.transaction.commit()
        raise Recusado(motivo)


def _duplicada(store: Any, commands: Any, audit: Any, agente: Any, instancia: str, agora: datetime) -> bool:
    """Mesma chave em duas máquinas: a instância volta depois de outra ter entrado (A→B→A em 30 min).
    Põe o Agent em quarentena (as duas máquinas param) e audita. O chamador faz o commit e avisa."""
    historico = store.historico_de_instancias(agente.id, agora - JANELA_DUPLICADA)
    if not instancia_voltou(historico, instancia):
        return False
    store.mudar_identidade(agente.id, QUARENTENA, agora=agora, motivo="identidade_duplicada")
    _cortar_acesso(store, commands, agente.id, QUARENTENA, agora)
    outras = sorted({i for _, i in historico if i != instancia})
    _auditar(audit, ator_tipo="system", ator=None, acao="agent.identidade.duplicada", recurso_tipo="agent",
             recurso=agente.id, agora=agora, antes={"identidade": APROVADA}, depois={"identidade": QUARENTENA},
             metadados={"instancia": instancia, "outras_instancias": outras[:10], "forca": agente.identity_strength})
    return True


class AutenticarSessaoDoAgent:
    """A única conferência de credencial do Agent (WebSocket e rotas HTTPS)."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def execute(self, *, token: str | None, agora: datetime) -> AgentAutenticado:
        if not token or not token.startswith("ast_") or len(token) > 200:
            raise Recusado("sessao_ausente")
        achado = self.store.sessao(hash_de(token))
        if achado is None:
            raise Recusado("sessao_invalida")
        sessao, agente = achado
        if sessao.revoked_at is not None:
            raise Recusado("sessao_revogada")
        if sessao.expires_at <= agora:
            raise Recusado("sessao_vencida")
        if agente.identity_status != APROVADA:
            raise Recusado(f"agent_{agente.identity_status}")
        if not agente.enabled or agente.administrative_status == "disabled":
            raise Recusado("agent_desligado")
        return AgentAutenticado(agent_id=agente.id, agent_instance_id=sessao.agent_instance_id,
                                machine_id=agente.machine_id, sessao_id=sessao.id, sessao_expira_em=sessao.expires_at,
                                identidade=agente.identity_strength or FRACA)


class ConferirConexaoNova:
    """Antes de aceitar o WebSocket: a identidade duplicada também aparece pelas conexões."""

    def __init__(self, store: Any, commands: Any, audit: Any, transaction: Any,
                 avisar: Callable[[str], None] | None = None) -> None:
        self.store, self.commands, self.audit, self.transaction = store, commands, audit, transaction
        self.avisar = avisar or (lambda _agent_id: None)

    def execute(self, autenticado: AgentAutenticado, *, agora: datetime) -> bool:
        """True: pode conectar. False: identidade duplicada, Agent posto em quarentena."""
        agente = self.store.agent(autenticado.agent_id, travar=True)
        if agente is None or agente.identity_status != APROVADA:
            self.transaction.rollback()
            return False
        if not _duplicada(self.store, self.commands, self.audit, agente, autenticado.agent_instance_id, agora):
            self.transaction.rollback()  # só leitura: solta a trava
            return True
        self.transaction.commit()
        self.avisar(autenticado.agent_id)
        return False


class ConferirConexaoAberta:
    """A cada aviso ou a cada poucos segundos: a conexão aberta ainda vale?"""

    def __init__(self, store: Any) -> None:
        self.store = store

    def execute(self, *, agent_id: str, agent_instance_id: str, sessao_id: str,
                agora: datetime) -> tuple[str | None, Corte | None]:
        """``(sessão em uso, None)`` se continua (pode ser uma sessão mais nova da mesma instância);
        ``(None, corte)`` se cai."""
        agente = self.store.agent(agent_id)
        if agente is None or agente.identity_status == REVOGADA:
            return None, Corte("revoked", 4001)
        if agente.identity_status == QUARENTENA:
            return None, Corte("quarantined", 4001)
        if not agente.enabled or agente.administrative_status == "disabled":
            return None, Corte("disabled", 4001)
        sessao = self.store.sessao_por_id(sessao_id)
        if sessao is not None and sessao.revoked_at is None and sessao.expires_at > agora:
            return sessao.id, None
        mais_nova = self.store.sessao_valida_mais_nova(agent_id, agent_instance_id, agora)
        if mais_nova is not None:
            return mais_nova.id, None
        return None, Corte("session_expired", 4010)


class RegistrarHostnameDaConexao:
    """Sinal extra para identidade fraca: o nome que a máquina informa mudou desde a aprovação.
    Só registra na auditoria; não corta (o nome muda por motivos legítimos)."""

    def __init__(self, store: Any, audit: Any, transaction: Any) -> None:
        self.store, self.audit, self.transaction = store, audit, transaction

    def execute(self, agent_id: str, hostname: Any, *, agora: datetime) -> bool:
        agente = self.store.agent(agent_id)
        pedido = self.store.pedido_do_agent(agent_id)
        if agente is None or pedido is None or agente.identity_strength != FRACA or not isinstance(hostname, str):
            return False
        if hostname.strip().lower() == pedido.hostname.strip().lower():
            return False
        _auditar(self.audit, ator_tipo="agent", ator=agent_id, acao="agent.identidade.hostname_diferente",
                 recurso_tipo="agent", recurso=agent_id, agora=agora,
                 metadados={"aprovado": pedido.hostname, "informado": hostname[:180]})
        self.transaction.commit()
        return True


__all__ = [
    "AbrirSessaoDoAgent",
    "AgentAutenticado",
    "AprovarCadastro",
    "AutenticarSessaoDoAgent",
    "CodigoErrado",
    "ConferirConexaoAberta",
    "ConferirConexaoNova",
    "Conflito",
    "Corte",
    "LimiteAtingido",
    "ListarCadastros",
    "MudarIdentidadeDoAgent",
    "NaoEncontrado",
    "PedidoInvalido",
    "PedidoRecusado",
    "PedirCadastro",
    "PedirDesafioDoAgent",
    "Recusado",
    "RecusarCadastro",
    "RegistrarHostnameDaConexao",
    "TransicaoInvalida",
]
