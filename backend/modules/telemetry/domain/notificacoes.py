"""Notificações (ADR-095): o que vira aviso, para quem e por qual canal.

Ter permissão para ver uma informação não quer dizer receber aviso dela. Quatro coisas separadas decidem quem recebe:
a permissão (pode ver a automação, pode distribuir, é gestor), quem pediu a execução (ou é dono do agendamento),
quem foi apontado para resolver a pendência, e a escolha de cada pessoa.

Seis eventos, cada um com a sua escolha (abrangência e canais):
- da execução: ``intervencao`` (precisa de uma pessoa), ``concluida`` e ``falha``;
- da administração: ``distribuicao`` (resultado consolidado de uma distribuição);
- da infraestrutura: ``maquina_indisponivel`` e ``fila_sem_processamento`` (só gestores).

Uma **ocorrência** é o evento agregado, com chave estável: detectar de novo não cria outra, e cada pessoa recebe no
máximo um aviso por ocorrência. A execução que termina é uma ocorrência só (``fim:<id>``): concluída ou falha, nunca
as duas. Escolha que a pessoa nunca gravou vale o padrão do perfil; a gravada (até "não receber") é respeitada.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from modules.dispatch.domain.fila import NAO_COMECOU_A_TEMPO

INTERVENCAO, CONCLUIDA, FALHA = "intervencao", "concluida", "falha"
DISTRIBUICAO = "distribuicao"
MAQUINA_INDISPONIVEL, FILA_SEM_PROCESSAMENTO = "maquina_indisponivel", "fila_sem_processamento"
DE_EXECUCAO = (INTERVENCAO, CONCLUIDA, FALHA)
DE_INFRAESTRUTURA = (MAQUINA_INDISPONIVEL, FILA_SEM_PROCESSAMENTO)
EVENTOS = (*DE_EXECUCAO, DISTRIBUICAO, *DE_INFRAESTRUTURA)
# Avisos de um fluxo para pessoas escolhidas no próprio fluxo (bloco Avisar ou Perguntar): vão sempre ao portal.
FLUXO = "fluxo"

NENHUMA, MINHAS, SELECIONADAS, TODAS, RECEBER = "nenhuma", "minhas", "selecionadas", "todas", "receber"
ABRANGENCIAS: dict[str, tuple[str, ...]] = {
    **{e: (NENHUMA, MINHAS, SELECIONADAS, TODAS) for e in DE_EXECUCAO},
    DISTRIBUICAO: (NENHUMA, MINHAS, TODAS),
    **{e: (NENHUMA, RECEBER) for e in DE_INFRAESTRUTURA},
}
MAXIMO_DE_AUTOMACOES = 200

# Os tipos antigos (Fase 6) → o evento novo, para levar as escolhas já gravadas.
DOS_TIPOS_ANTIGOS = {"atencao": INTERVENCAO, "termino": CONCLUIDA, "erro": FALHA,
                     "maquina_offline": MAQUINA_INDISPONIVEL, "fila_parada": FILA_SEM_PROCESSAMENTO}

# Fila sem processamento: só depois deste tempo de espera anormal (oscilação de minutos não vira aviso).
TOLERANCIA_DA_FILA = timedelta(minutes=15)
# Ocorrência mais velha que isto não vira aviso: ligar o recurso (ou voltar de uma parada) não despeja avisos antigos.
JANELA_DE_DETECCAO = timedelta(hours=24)

SITUACOES_DE_ERRO = frozenset({"failed", "timed_out", "partially_succeeded", "lost"})
# Cancelamentos que ninguém pediu: o Portal parou a execução por um motivo dele, então é falha.
CANCELAMENTOS_DO_PORTAL = (NAO_COMECOU_A_TEMPO, "Sem comunicação", "Ninguém resolveu")


class PreferenciaInvalida(ValueError):
    pass


@dataclass(frozen=True)
class Escolha:
    abrangencia: str
    portal: bool = True
    email: bool = False
    automacoes: frozenset[int] = frozenset()

    @property
    def recebe(self) -> bool:
        return self.abrangencia != NENHUMA and (self.portal or self.email)

    def como_dict(self) -> dict[str, Any]:
        return {"abrangencia": self.abrangencia, "portal": self.portal, "email": self.email,
                "automacoes": sorted(self.automacoes)}


@dataclass(frozen=True)
class Pessoa:
    user_id: int
    email: str | None
    gestor: bool = False
    distribui: bool = False
    escolhas: Mapping[str, Escolha] = field(default_factory=dict)
    email_destino: str | None = None

    @property
    def endereco(self) -> str | None:
        return endereco_valido(self.email_destino) or endereco_valido(self.email)


@dataclass(frozen=True)
class Ocorrencia:
    chave: str
    evento: str
    titulo: str
    texto: str
    quando: datetime
    automation_id: int | None = None
    execution_id: str | None = None
    link: str | None = None
    # Quem pediu a execução (ou é dono do agendamento) e quem foi apontado para resolver a pendência.
    solicitante: int | None = None
    responsaveis: frozenset[int] = frozenset()
    # Quem criou a distribuição.
    distribuidor: int | None = None

    @property
    def tipos(self) -> frozenset[str]:
        return frozenset({self.evento})


@dataclass(frozen=True)
class Destino:
    user_id: int
    portal: bool
    email: str | None


def endereco_valido(email: str | None) -> str | None:
    limpo = (email or "").strip().lower()
    if "@" not in limpo or " " in limpo or limpo.startswith("@") or limpo.endswith("@"):
        return None
    usuario, _, dominio = limpo.rpartition("@")
    return limpo if usuario and "." in dominio and len(limpo) <= 255 else None


# -- escolhas -------------------------------------------------------------------------------------------------------

def disponiveis(gestor: bool, distribui: bool) -> tuple[str, ...]:
    """Os eventos que a pessoa pode escolher: distribuição só para quem distribui; infraestrutura só para gestores."""
    return tuple(e for e in EVENTOS
                 if e in DE_EXECUCAO or (e == DISTRIBUICAO and distribui) or (e in DE_INFRAESTRUTURA and gestor))


def padrao(evento: str, distribui: bool = False) -> Escolha:
    """Ponto de partida de quem nunca escolheu: as próprias execuções (e distribuições), só no portal."""
    if evento in DE_EXECUCAO or (evento == DISTRIBUICAO and distribui):
        return Escolha(MINHAS, portal=True, email=False)
    return Escolha(NENHUMA, portal=True, email=False)


def _escolha(evento: str, dados: Mapping[str, Any]) -> Escolha:
    abrangencia = str(dados.get("abrangencia") or NENHUMA)
    if abrangencia not in ABRANGENCIAS[evento]:
        raise PreferenciaInvalida(f"abrangência inválida para {evento}: {abrangencia}")
    automacoes = dados.get("automacoes") or []
    if not isinstance(automacoes, list) or len(automacoes) > MAXIMO_DE_AUTOMACOES:
        raise PreferenciaInvalida("lista de automações inválida")
    try:
        ids = frozenset(int(a) for a in automacoes)
    except (TypeError, ValueError) as exc:
        raise PreferenciaInvalida("lista de automações inválida") from exc
    if abrangencia == SELECIONADAS and not ids:
        raise PreferenciaInvalida("escolha ao menos uma automação, ou outra abrangência")
    return Escolha(abrangencia, portal=bool(dados.get("portal", True)), email=bool(dados.get("email", False)),
                   automacoes=ids if abrangencia == SELECIONADAS else frozenset())


def escolhas_de(guardadas: Mapping[str, Any] | None, gestor: bool, distribui: bool) -> dict[str, Escolha]:
    """A escolha valendo de cada evento disponível: a gravada, senão o padrão. Gravada inválida vale "não receber"
    (nunca liga o que a pessoa não ligou)."""
    saida: dict[str, Escolha] = {}
    for evento in disponiveis(gestor, distribui):
        dados = (guardadas or {}).get(evento)
        if isinstance(dados, Mapping):
            try:
                saida[evento] = _escolha(evento, dados)
            except PreferenciaInvalida:
                saida[evento] = Escolha(NENHUMA)
        else:
            saida[evento] = padrao(evento, distribui)
    return saida


def validar_escolhas(dados: Any, gestor: bool, distribui: bool,
                     pode_ver_automacao: Callable[[int], bool] = lambda _: True) -> dict[str, dict[str, Any]]:
    """As escolhas enviadas pela tela, conferidas: evento que a pessoa não pode escolher é recusado; automação que ela
    não pode ver também."""
    if not isinstance(dados, Mapping):
        raise PreferenciaInvalida("envie as escolhas por evento")
    permitidos = disponiveis(gestor, distribui)
    saida: dict[str, dict[str, Any]] = {}
    for evento, valor in dados.items():
        if evento not in EVENTOS:
            raise PreferenciaInvalida(f"evento desconhecido: {evento}")
        if evento not in permitidos:
            raise PreferenciaInvalida("este aviso não está disponível para o seu perfil")
        if not isinstance(valor, Mapping):
            raise PreferenciaInvalida(f"escolha inválida para {evento}")
        escolha = _escolha(evento, valor)
        negadas = [a for a in escolha.automacoes if not pode_ver_automacao(a)]
        if negadas:
            raise PreferenciaInvalida("uma das automações escolhidas não está disponível para você")
        saida[evento] = escolha.como_dict()
    return saida


def dos_tipos_antigos(tipos: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Leva as escolhas da Fase 6: tipo ligado → todas as automações (como era), portal e e-mail; desligado → não
    receber. Quem tinha linha gravada escolheu: nada volta ligado pelo padrão novo."""
    ligados = {DOS_TIPOS_ANTIGOS[t] for t in tipos if t in DOS_TIPOS_ANTIGOS}
    saida: dict[str, dict[str, Any]] = {}
    for evento in EVENTOS:
        if evento in ligados:
            abrangencia = RECEBER if evento in DE_INFRAESTRUTURA else TODAS
            saida[evento] = Escolha(abrangencia, portal=True, email=True).como_dict()
        elif evento != DISTRIBUICAO:
            saida[evento] = Escolha(NENHUMA, portal=True, email=False).como_dict()
    return saida


# -- quem recebe ----------------------------------------------------------------------------------------------------

def destinatarios(ocorrencia: Ocorrencia, pessoas: Iterable[Pessoa],
                  pode: Callable[[Pessoa, str, int], bool]) -> list[Destino]:
    """Quem recebe a ocorrência e por qual canal. ``pode(pessoa, acao, automation_id)`` é a permissão de agora
    (``ver`` ou ``distribuir``). Um destino por pessoa; sem canal que sirva, a pessoa fica de fora."""
    saida: list[Destino] = []
    vistos: set[int] = set()
    for p in pessoas:
        if p.user_id in vistos:
            continue
        escolha = p.escolhas.get(ocorrencia.evento)
        if escolha is None or not escolha.recebe or not _na_abrangencia(ocorrencia, p, escolha, pode):
            continue
        endereco = p.endereco if escolha.email else None
        if not escolha.portal and endereco is None:
            continue
        vistos.add(p.user_id)
        saida.append(Destino(p.user_id, escolha.portal, endereco))
    return saida


def _na_abrangencia(o: Ocorrencia, p: Pessoa, e: Escolha, pode: Callable[[Pessoa, str, int], bool]) -> bool:
    if o.evento in DE_EXECUCAO:
        if o.automation_id is None:
            return False
        if e.abrangencia == MINHAS:
            dentro = p.user_id == o.solicitante or p.user_id in o.responsaveis
        elif e.abrangencia == SELECIONADAS:
            dentro = o.automation_id in e.automacoes
        else:
            dentro = e.abrangencia == TODAS
        return dentro and pode(p, "ver", o.automation_id)
    if o.evento == DISTRIBUICAO:
        if not p.distribui or o.automation_id is None:
            return False
        dentro = p.user_id == o.distribuidor if e.abrangencia == MINHAS else e.abrangencia == TODAS
        return dentro and pode(p, "distribuir", o.automation_id)
    if o.evento in DE_INFRAESTRUTURA:
        return p.gestor and e.abrangencia == RECEBER
    return False


def recente(quando: datetime | None, agora: datetime) -> bool:
    return quando is not None and agora - quando <= JANELA_DE_DETECCAO


# -- ocorrências ----------------------------------------------------------------------------------------------------

def _curto(texto: str | None, limite: int = 160) -> str | None:
    """A primeira linha, sem rastro técnico longo: o aviso é para ler de relance."""
    if not texto:
        return None
    linha = texto.strip().splitlines()[0].strip()
    return linha if len(linha) <= limite else linha[: limite - 1].rstrip() + "…"


def _itens(n: int) -> str:
    return f"{n} {'item' if n == 1 else 'itens'}"


def fim_de_execucao(execution_id: str, situacao: str, automation_id: int | None, automacao: str | None,
                    quando: datetime, falha: str | None = None, solicitante: int | None = None,
                    itens: Mapping[str, int] | None = None) -> Ocorrencia | None:
    """Execução que terminou: concluída (com sucesso) ou falha, nunca as duas. Cancelada por uma pessoa não vira aviso
    (quem cancelou já sabe); cancelada pelo Portal (fila, comunicação, prazo) é falha. ``itens``: quantos ok e com erro."""
    nome = automacao or "Automação"
    contagem = itens or {}
    erros = int(contagem.get("erro", 0))
    total = int(contagem.get("total", 0))
    pelo_portal = situacao == "cancelled" and (falha or "").startswith(CANCELAMENTOS_DO_PORTAL)
    if situacao == "succeeded":
        texto = "Execução concluída com sucesso." + (f" {_itens(total)} processados." if total > 1 else
                                                      " 1 item processado." if total == 1 else "")
        return Ocorrencia(f"fim:{execution_id}", CONCLUIDA, nome, texto, quando, automation_id, execution_id,
                          f"/execucoes/{execution_id}", solicitante=solicitante)
    if situacao not in SITUACOES_DE_ERRO and not pelo_portal:
        return None
    if situacao == "partially_succeeded" or (erros and situacao != "timed_out"):
        texto = (f"A execução terminou com {_itens(erros)} que apresentaram falha." if erros
                 else "A execução terminou, mas parte dos itens falhou.")
    elif situacao == "timed_out":
        texto = "A execução passou do tempo limite e foi encerrada."
    elif situacao == "cancelled":
        texto = f"A execução foi encerrada pelo Portal: {_curto(falha)}"
    elif situacao == "lost":
        texto = "A execução foi interrompida na máquina."
    else:
        motivo = _curto(falha)
        texto = "A execução terminou com erro." + (f" Motivo: {motivo}" if motivo else "")
    return Ocorrencia(f"fim:{execution_id}", FALHA, nome, texto, quando, automation_id, execution_id,
                      f"/execucoes/{execution_id}", solicitante=solicitante)


def intervencao_por_motivo(execution_id: str, motivo: str | None, itens: list[str], automation_id: int | None,
                           automacao: str | None, quando: datetime, solicitante: int | None = None,
                           responsaveis: frozenset[int] = frozenset()) -> Ocorrencia:
    """Itens aguardando uma pessoa pelo mesmo motivo, na mesma execução: um aviso só (motivo diferente, aviso
    diferente, para não esconder ações distintas)."""
    nome = automacao or "Automação"
    marca = hashlib.sha1((motivo or "").strip().lower().encode()).hexdigest()[:12]
    quem = (f"O item {itens[0]} precisa" if len(itens) == 1 else f"{_itens(len(itens))} precisam") if itens \
        else "A execução precisa"
    texto = f"{quem} de uma pessoa" + (f": {_curto(motivo)}" if motivo else ".")
    return Ocorrencia(f"atencao:{execution_id}:{marca}", INTERVENCAO, nome, texto, quando, automation_id, execution_id,
                      "/pendencias", solicitante=solicitante, responsaveis=responsaveis)


def pessoa_agora(chave: str, execution_id: str, automation_id: int | None, automacao: str | None,
                 motivo: str, orientacao: str | None, prazo_s: int, item: str | None, quando: datetime,
                 solicitante: int | None = None) -> Ocorrencia:
    """A automação espera uma pessoa agora (ADR-094, ex.: CAPTCHA): um aviso por espera, enquanto ela estiver aberta.
    Sem nome de máquina no texto (o Operator não vê a infraestrutura); Pendências mostra onde."""
    nome = automacao or "Automação"
    minutos = max(prazo_s // 60, 1)
    partes = [f"A execução está aguardando uma pessoa: {motivo.rstrip('.')}."]
    if item:
        partes.append(f"Item: {item}.")
    if orientacao:
        partes.append(orientacao.rstrip(".") + ".")
    partes.append(f"Se ninguém resolver em {minutos} min, a execução é encerrada.")
    return Ocorrencia(f"pessoa:{chave}", INTERVENCAO, nome, " ".join(partes), quando, automation_id, execution_id,
                      "/pendencias", solicitante=solicitante)


def cancelamento_sem_resposta(execution_id: str, attempt_id: str, automation_id: int | None, automacao: str | None,
                              recebido: bool, desde: datetime, solicitante: int | None = None) -> Ocorrencia:
    """Cancelamento pedido e não atendido em 2 min: alguém precisa encerrar no Portal ou conferir a máquina."""
    nome = automacao or "Automação"
    texto = ("A automação recebeu o cancelamento e não parou em 2 min." if recebido
             else "A automação não recebeu o cancelamento em 2 min.")
    return Ocorrencia(f"cancelamento_sem_resposta:{attempt_id}", INTERVENCAO, nome, texto + " Use Encerrar na execução.",
                      desde, automation_id, execution_id, f"/execucoes/{execution_id}", solicitante=solicitante)


def resultado_da_distribuicao(dist_id: str, situacao: str, automation_id: int, automacao: str | None, versao: str,
                              prontas: int, falhas: int, quando: datetime, distribuidor: int | None) -> Ocorrencia | None:
    """Uma distribuição que acabou: um aviso consolidado (concluída, ou com pendências), nunca um por máquina."""
    nome = f"{automacao or 'Automação'} — v{versao}"
    if situacao == "concluida":
        return Ocorrencia(f"distribuicao:{dist_id}:concluida", DISTRIBUICAO, nome,
                          "Todas as máquinas selecionadas foram atualizadas.", quando, automation_id,
                          link=f"/automations/{automation_id}#tecnico", distribuidor=distribuidor)
    if situacao != "com_problemas":
        return None
    maquinas = lambda n: f"{n} {'máquina' if n == 1 else 'máquinas'}"  # noqa: E731
    texto = (f"{maquinas(prontas)} {'atualizada' if prontas == 1 else 'atualizadas'}. " if prontas else "") + \
        f"{maquinas(falhas)} {'apresentou' if falhas == 1 else 'apresentaram'} falha."
    return Ocorrencia(f"distribuicao:{dist_id}:com_problemas:{falhas}", DISTRIBUICAO, nome, texto, quando,
                      automation_id, link=f"/automations/{automation_id}#distribuicao", distribuidor=distribuidor)


def maquina_indisponivel(maquina_id: str, nome: str, ultimo_sinal: datetime | None, online: bool,
                         agora: datetime) -> Ocorrencia | None:
    """Uma ocorrência por queda (o último sinal identifica a queda): uma hora fora não repete o aviso. Máquina que
    nunca deu sinal, ou que caiu há mais de um dia, não vira aviso."""
    if online or not recente(ultimo_sinal, agora):
        return None
    assert ultimo_sinal is not None
    return Ocorrencia(f"offline:{maquina_id}:{ultimo_sinal.isoformat()}", MAQUINA_INDISPONIVEL,
                      f"{nome} está indisponível", f"{nome} está indisponível para processamento.", ultimo_sinal,
                      link=f"/maquinas/{maquina_id}")


def fila_sem_processamento(parados_desde: list[datetime], agora: datetime,
                           tolerancia: timedelta = TOLERANCIA_DA_FILA) -> Ocorrencia | None:
    """Há execução esperando por um motivo anormal (máquina sem sinal, nenhuma compatível, versão sem preparar...) há
    mais que a tolerância. Fila só ocupada (as máquinas rodando outras coisas) não entra em ``parados_desde``.
    A espera mais antiga identifica a parada: cada parada avisa uma vez."""
    if not parados_desde:
        return None
    desde = min(parados_desde)
    if agora - desde < tolerancia or not recente(desde, agora):
        return None
    n = len(parados_desde)
    texto = (f"{n} execuções aguardando sem possibilidade de processamento." if n > 1
             else "Uma execução está aguardando sem possibilidade de processamento.")
    return Ocorrencia(f"fila_parada:{desde.isoformat()}", FILA_SEM_PROCESSAMENTO, "Fila sem processamento", texto,
                      agora, link="/fila")
