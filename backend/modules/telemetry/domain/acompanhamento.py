"""O que está acontecendo agora numa execução, a partir dos eventos da automação.

Função pura (sem banco): recebe os eventos do contrato ``automation-events/v1`` e
devolve etapa e item em andamento, progresso, a tela atual com "N s nesta tela"
(decisão 11), os passos com imagem, as atenções, a pausa em curso, a espera declarada e
o último sinal. ``situacao_do_agora`` resume tudo isso numa linha para o Painel.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Sem nenhum evento da automação por mais que isso, o Painel avisa "sem sinal" (decisão de 12/11/2026).
SEM_SINAL = timedelta(minutes=10)


@dataclass(frozen=True)
class EventoDaAutomacao:
    id: str
    tipo: str
    payload: dict[str, Any]
    quando: datetime
    tentativa: str
    sequencia: int = 0


def _abertos(eventos: list[EventoDaAutomacao], inicio: str, fim: str, chave: tuple[str, ...]) -> list[EventoDaAutomacao]:
    """Inícios sem o fim correspondente (mesma chave), na ordem em que começaram."""
    abertos: dict[tuple, EventoDaAutomacao] = {}
    for e in eventos:
        k = (e.tentativa, *(e.payload.get(c) for c in chave))
        if e.tipo == inicio:
            abertos[k] = e
        elif e.tipo == fim:
            abertos.pop(k, None)
    return sorted(abertos.values(), key=lambda e: (e.quando, e.sequencia, e.id))


def _iso(valor: datetime | None) -> str | None:
    return valor.isoformat() if valor else None


def _e_espera(e: EventoDaAutomacao) -> bool:
    return e.tipo == "espera.atualizada" or (e.tipo == "log" and bool(e.payload.get("espera")))


def _espera(atuais: list[EventoDaAutomacao]) -> dict[str, Any] | None:
    """A automação está esperando quando os últimos eventos são só de espera (``espera.atualizada``
    ou log marcado ``espera``). Qualquer outro evento depois disso encerra a espera."""
    seguidos: list[EventoDaAutomacao] = []
    for e in reversed(atuais):
        if not _e_espera(e):
            break
        seguidos.append(e)
    if not seguidos:
        return None
    ultimo, primeiro = seguidos[0], seguidos[-1]
    declarados = [d for d in (_data(e.payload.get("desde")) for e in seguidos if e.tipo == "espera.atualizada") if d]
    desde = min([primeiro.quando, *declarados])
    rotulo = ultimo.payload.get("rotulo") if ultimo.tipo == "espera.atualizada" else ultimo.payload.get("texto")
    return {"rotulo": (str(rotulo)[:160] if rotulo else None), "desde": _iso(desde), "item": ultimo.payload.get("item")}


def situacao_do_agora(*, job_status: str, parada: dict[str, Any] | None, pausa: dict[str, Any] | None,
                      espera: dict[str, Any] | None, ultimo_sinal: datetime | None, desde: datetime | None,
                      agora: datetime, sinal_da_instancia: datetime | None = None,
                      aviso_sem_comunicacao: timedelta | None = None, sem_comunicacao: timedelta | None = None,
                      prazo_do_cancelamento: timedelta | None = None,
                      janelas: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Uma linha só para o cartão do Painel, da mais importante para a menos: cancelamento sem
    resposta (erro), comunicação não ativa, cancelando, parada pedida, pausa declarada, espera
    declarada, sem sinal da automação. ``None``: rodando normal.

    ``sinal_da_instancia`` (modo direto): o último pedido da instância ao Portal. Os prazos vêm de
    ``modules.dispatch.domain.comunicacao``."""
    pedido_em = parada.get("pedido_em") if parada else None
    if (parada and parada.get("tipo") == "cancelar" and prazo_do_cancelamento is not None and pedido_em is not None
            and agora - pedido_em >= prazo_do_cancelamento):
        return {"tipo": "cancelamento_sem_resposta", "desde": _iso(pedido_em), "recebido": bool(parada.get("recebido_em"))}
    if (sinal_da_instancia is not None and aviso_sem_comunicacao is not None
            and agora - sinal_da_instancia >= aviso_sem_comunicacao):
        return {"tipo": "sem_comunicacao", "desde": _iso(sinal_da_instancia),
                "cancela_em": _iso(sinal_da_instancia + sem_comunicacao) if sem_comunicacao else None}
    if job_status == "cancelling" or (parada and parada.get("tipo") == "cancelar"):
        return {"tipo": "cancelando", "desde": _iso(parada.get("pedido_em")) if parada else None,
                "recebido": bool(parada and parada.get("recebido_em"))}
    if parada and parada.get("tipo") == "parar_apos_item":
        return {"tipo": "parando", "desde": _iso(parada.get("pedido_em")), "recebido": bool(parada.get("recebido_em"))}
    if pausa:
        return {"tipo": "pausa", "motivo": pausa.get("motivo"), "detalhe": pausa.get("detalhe"), "desde": pausa.get("desde")}
    paradas = [j for j in janelas or [] if j["item"] and j["pausa"]]
    if paradas:
        return {"tipo": "janela_esperando", "quantas": len(paradas), "de": len([j for j in janelas or [] if j["item"]]),
                "detalhe": paradas[0]["pausa"]["detalhe"], "desde": min(j["pausa"]["desde"] for j in paradas)}
    if espera:
        return {"tipo": "espera", "rotulo": espera.get("rotulo"), "desde": espera.get("desde")}
    referencia = ultimo_sinal or desde
    if referencia is not None and agora - referencia > SEM_SINAL:
        return {"tipo": "sem_sinal", "desde": _iso(referencia)}
    return None


def _data(texto: Any) -> datetime | None:
    if not isinstance(texto, str):
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def _pausa(e: EventoDaAutomacao | None) -> dict[str, Any] | None:
    if e is None:
        return None
    # A espera por uma pessoa (ADR-094) traz também a orientação e o prazo, para a tela contar o tempo.
    extra = {k: e.payload[k] for k in ("orientacao", "prazo_s") if e.payload.get(k) is not None}
    return {"motivo": e.payload.get("motivo"), "detalhe": e.payload.get("detalhe"), "desde": _iso(e.quando), **extra}


def _tela(ultimo: EventoDaAutomacao, atuais: list[EventoDaAutomacao], agora: datetime, rodando: bool) -> dict[str, Any]:
    espera = next((e for e in reversed(atuais) if e.tipo == "espera.atualizada" and e.quando >= ultimo.quando), None)
    desde = (_data(espera.payload.get("desde")) if espera else None) or ultimo.quando
    return {
        "imagem_id": ultimo.payload["imagem_id"],
        "rotulo": ultimo.payload.get("rotulo"),
        "tipo": ultimo.payload.get("tipo"),
        "item": ultimo.payload.get("item"),
        "quando": _iso(ultimo.quando),
        "desde": _iso(desde),
        # Só conta enquanto roda: depois do fim, "há N s nesta tela" não faz sentido.
        "segundos_nesta_tela": max(int((agora - desde).total_seconds()), 0) if rodando and desde else None,
        "espera_rotulo": espera.payload.get("rotulo") if espera else None,
    }


def _janelas(eventos: list[EventoDaAutomacao], agora: datetime, rodando: bool) -> list[dict[str, Any]]:
    """As janelas de uma execução que trata vários itens ao mesmo tempo (ADR-083). O contrato não tem "janela": cada
    janela trata um item por vez, então itens abertos juntos são janelas diferentes. O item novo fica no lugar que
    vagou por último: a janela que termina um item pega o próximo logo em seguida (no SDK, sem nada no meio). Antes era
    o primeiro lugar vago, e quando a janela 2 terminava antes da 1, a empresa dela caía na tela 1. Menos de duas:
    lista vazia, e a tela é uma só, como sempre."""
    lugares: list[dict[str, Any]] = []
    onde: dict[tuple[str, Any], dict[str, Any]] = {}
    for e in eventos:
        item = e.payload.get("item")
        chave = (e.tentativa, item)
        if e.tipo == "item.iniciado" and not (chave in onde and onde[chave]["aberto"] == item):
            vagos = [x for x in lugares if x["tentativa"] == e.tentativa and x["aberto"] is None]
            lugar = max(vagos, key=lambda x: x["vagou"]) if vagos else None
            if lugar is None:
                lugar = {"tentativa": e.tentativa, "itens": [], "eventos": [], "passo": None}
                lugares.append(lugar)
            lugar.update(aberto=item, rotulo=e.payload.get("rotulo"), inicio=e.quando, eventos=[], vagou=None)
            lugar["itens"].append(item)
            onde[chave] = lugar
        lugar = onde.get(chave)
        if lugar is None:
            continue
        lugar["eventos"].append(e)
        if e.tipo == "passo" and e.payload.get("imagem_id"):
            lugar["passo"] = e
        elif e.tipo == "item.concluido" and lugar["aberto"] == item:
            lugar["aberto"] = None
            lugar["vagou"] = (e.quando, e.sequencia)
    if len(lugares) < 2:
        return []
    saida = []
    for numero, lugar in enumerate(lugares, 1):
        do_item, aberto = lugar["eventos"], lugar["aberto"] if rodando else None
        etapas = _abertos(do_item, "etapa.iniciada", "etapa.concluida", ("etapa",)) if aberto else []
        pausas = _abertos(do_item, "pausa.iniciada", "pausa.concluida", ("motivo",)) if aberto else []
        sinal = do_item[-1].quando
        saida.append({
            "numero": numero, "tentativa": lugar["tentativa"],
            # ``item`` vazio: esta janela está sem item agora (entre um e outro, ou já acabou).
            "item": aberto, "rotulo": lugar["rotulo"] if aberto else None, "itens": list(dict.fromkeys(lugar["itens"])),
            "desde": _iso(lugar["inicio"]) if aberto else None,
            "etapa": etapas[-1].payload.get("etapa") if etapas else None,
            "pausa": _pausa(pausas[-1] if pausas else None),
            "espera": _espera(do_item) if aberto and not pausas else None,
            "sem_sinal_desde": _iso(sinal) if aberto and not pausas and agora - sinal > SEM_SINAL else None,
            # O último print da janela; logo depois de trocar de item ainda é o do anterior (ver o ``item`` da tela).
            "tela": _tela(lugar["passo"], do_item, agora, rodando) if lugar["passo"] else None,
        })
    return saida


def estado(eventos: list[EventoDaAutomacao], agora: datetime, *, rodando: bool, limite_passos: int = 60,
           tentativas: set[str] | None = None) -> dict[str, Any]:
    """``tentativas``: a mais recente de cada job, para as janelas (padrão: a do último evento)."""
    ordenados = sorted(eventos, key=lambda e: (e.quando, e.sequencia, e.id))
    # Só a tentativa mais recente descreve o "agora"; as anteriores ficam no histórico de passos.
    ultima = ordenados[-1].tentativa if ordenados else None
    atuais = [e for e in ordenados if e.tentativa == ultima]

    etapas = _abertos(atuais, "etapa.iniciada", "etapa.concluida", ("etapa", "item"))
    itens = _abertos(atuais, "item.iniciado", "item.concluido", ("item",))
    pausas = _abertos(atuais, "pausa.iniciada", "pausa.concluida", ("motivo", "item"))
    progresso = next((e for e in reversed(atuais) if e.tipo == "progresso"), None)
    conclusao = next((e for e in reversed(atuais) if e.tipo == "execucao.concluida"), None)

    passos = [e for e in ordenados if e.tipo == "passo"]
    com_imagem = [e for e in passos if e.payload.get("imagem_id")]
    tela = _tela(com_imagem[-1], atuais, agora, rodando) if com_imagem else None
    janelas = _janelas([e for e in ordenados if e.tentativa in (tentativas or {ultima})], agora, rodando)
    pausa = pausas[-1] if pausas else None
    trabalhando = [j for j in janelas if j["item"] and not j["pausa"]]
    if pausa is not None and trabalhando and any(j["item"] == pausa.payload.get("item") for j in janelas):
        pausa = None  # só a janela dela está parada: quem mostra é a janela, não a execução inteira

    return {
        "etapa_atual": None if not etapas else {
            "etapa": etapas[-1].payload.get("etapa"), "item": etapas[-1].payload.get("item"),
            "desde": _iso(etapas[-1].quando), "tarefas_previstas": etapas[-1].payload.get("tarefas_previstas")},
        "item_atual": None if not itens else {
            "item": itens[-1].payload.get("item"), "rotulo": itens[-1].payload.get("rotulo"), "desde": _iso(itens[-1].quando)},
        "progresso": None if progresso is None else {
            "atual": progresso.payload.get("atual"), "total": progresso.payload.get("total"),
            "rotulo": progresso.payload.get("rotulo"), "item": progresso.payload.get("item")},
        "pausa": _pausa(pausa),
        "conclusao": None if conclusao is None else {
            "situacao": conclusao.payload.get("situacao"), "resumo": conclusao.payload.get("resumo"),
            "quando": _iso(conclusao.quando)},
        "tela": tela,
        "janelas": janelas,
        "passos": [{"id": e.id, "rotulo": e.payload.get("rotulo"), "tipo": e.payload.get("tipo"),
                    "imagem_id": e.payload.get("imagem_id"), "item": e.payload.get("item"), "quando": _iso(e.quando)}
                   for e in passos[-limite_passos * max(len(janelas), 1):]],
        "atencoes": [{"id": e.id, "item": e.payload.get("item"), "motivo": e.payload.get("motivo"), "quando": _iso(e.quando)}
                     for e in ordenados if e.tipo == "atencao"],
        "espera": _espera(atuais) if rodando and not pausas and len(trabalhando) < 2 else None,
        "ultimo_sinal": atuais[-1].quando if atuais else None,
    }
