"""O histórico de uma máquina na distribuição, etapa por etapa (21/12/2026).

Antes, o histórico só ganhava uma linha quando o **estado** mudava, e "Preparando" valia para seis etapas diferentes. Agora
cada etapa da implantação tem a sua linha, que muda no lugar: começa ``em_andamento`` e termina com a situação, a duração
e o detalhe que a máquina contou. As linhas de estado (na fila, enviada, aguardando configuração, pronta, falhou...)
continuam.

Uma linha de etapa: ``{estado, etapa, situacao, em, detalhe, duracao_ms?, itens?}`` (``itens``: os testes que não
aprovaram, um texto por teste). As de estado seguem ``{estado, em, detalhe}``. Tudo vem do que a máquina mandou: o
andamento (``agent.desired_state.status``) abre a etapa e o relatório (``agent.implantacao.relatorio``) a completa.

O Agent recomeça as etapas a cada volta (a máquina esperando os dados refaz a conferência várias vezes): a etapa que já
terminou neste envio não aparece de novo, e a mesma espera não se repete.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from modules.fleet.domain import distribuicao as d

Historico = list[dict[str, Any]]

EM_CURSO = ("em_andamento", "aguardando")
_ESTADO_DA_ETAPA = {"diagnostico": d.VERIFICANDO, "download": d.BAIXANDO, "integridade": d.VERIFICANDO,
                    "testes": d.TESTANDO}
# A espera (ou a recusa) já conta o que houve na etapa: uma linha só, não duas.
_ETAPA_DO_ESTADO = {d.AGUARDANDO_CONFIGURACAO: "configuracao", d.NAO_ATENDE: "diagnostico"}
_ORDEM = {etapa: n for n, etapa in enumerate(d.ETAPAS)}
MAXIMO_DO_DETALHE = 500
MAXIMO_DE_TESTES = 5


def _cortar(texto: str) -> str:
    """Até ``MAXIMO_DO_DETALHE``, guardando o começo e o fim (o pip e o import põem a causa no fim)."""
    if len(texto) <= MAXIMO_DO_DETALHE:
        return texto
    return f"{texto[:150]} … {texto[-(MAXIMO_DO_DETALHE - 153):]}"


def _copia(historico: Historico | None) -> Historico:
    return [dict(h) for h in historico or []]


def _inicio_do_envio(historico: Historico) -> int:
    """Onde começa o envio atual: tentar de novo recomeça as etapas."""
    return next((i + 1 for i in range(len(historico) - 1, -1, -1)
                 if historico[i].get("estado") in (d.NA_FILA, d.ENVIADA)), 0)


def _depois_da_espera(historico: Historico) -> int:
    inicio = _inicio_do_envio(historico)
    return next((i + 1 for i in range(len(historico) - 1, inicio - 1, -1)
                 if historico[i].get("estado") == d.AGUARDANDO_CONFIGURACAO), inicio)


def _ultima(historico: Historico, etapa: str) -> int | None:
    return next((i for i in range(len(historico) - 1, _inicio_do_envio(historico) - 1, -1)
                 if historico[i].get("etapa") == etapa), None)


def _por_no_lugar(historico: Historico, etapa: str, situacao: str, em: datetime) -> dict[str, Any]:
    """Uma linha nova no lugar da etapa: antes das etapas seguintes e do fim (o relatório pode chegar depois delas)."""
    lugar = next((i for i in range(_depois_da_espera(historico), len(historico))
                  if _ORDEM.get(str(historico[i].get("etapa")), -1) > _ORDEM[etapa]
                  or historico[i].get("estado") in d.TERMINAIS), len(historico))
    quando = historico[lugar]["em"] if lugar < len(historico) else d.iso(em)
    linha = {"estado": _ESTADO_DA_ETAPA.get(etapa, d.PREPARANDO), "etapa": etapa, "situacao": situacao, "em": quando,
             "detalhe": None}
    historico.insert(lugar, linha)
    return linha


def com_etapa(historico: Historico | None, etapa: str, em: datetime) -> Historico:
    """A máquina entrou na etapa. As anteriores ainda abertas terminaram: elas andam uma de cada vez."""
    saida = _copia(historico)
    if etapa not in _ORDEM or etapa == "disponivel":
        return saida
    ultima = _ultima(saida, etapa)
    if ultima is not None and (saida[ultima]["situacao"] not in EM_CURSO or ultima >= _depois_da_espera(saida)):
        return saida
    for linha in saida[_inicio_do_envio(saida):]:
        if linha.get("situacao") == "em_andamento" and _ORDEM[linha["etapa"]] < _ORDEM[etapa]:
            linha["situacao"] = "concluida"
    _por_no_lugar(saida, etapa, "em_andamento", em)
    return saida[-d.MAXIMO_NO_HISTORICO:]


def com_estado(historico: Historico | None, estado: str, em: datetime, detalhe: str | None = None) -> Historico:
    """A linha de um estado. A mesma espera de novo (o Agent refez a conferência e nada mudou) não se repete."""
    saida = _copia(historico)
    etapa = _ETAPA_DO_ESTADO.get(estado)
    while etapa and saida and saida[-1].get("etapa") == etapa and saida[-1]["situacao"] in EM_CURSO:
        saida.pop()
    if (estado == d.AGUARDANDO_CONFIGURACAO and saida and saida[-1].get("estado") == estado
            and saida[-1].get("detalhe") == detalhe):
        return saida
    if estado == d.PRONTA:
        for linha in saida[_inicio_do_envio(saida):]:
            if linha.get("situacao") in EM_CURSO:
                linha["situacao"] = "concluida"
    return d.com_historico(saida, estado, em, detalhe)


def com_relatorio(historico: Historico | None, relatorio: Mapping[str, Any], em: datetime, *,
                  encerrada: bool = False) -> Historico:
    """Completa as etapas com o relatório: situação, duração, detalhe e testes que não aprovaram. ``encerrada``: a linha
    já terminou (o relatório do fim chega depois do andamento): completa, sem abrir nada."""
    saida = _copia(historico)
    etapas = {e.get("etapa"): e for e in relatorio.get("etapas") or [] if isinstance(e, Mapping)}
    contada_no_estado = _ETAPA_DO_ESTADO.get(str(relatorio.get("situacao")))
    for etapa in d.ETAPAS[:-1]:
        dados = etapas.get(etapa) or {}
        situacao = str(dados.get("situacao") or "pendente")
        if (situacao == "pendente" or (situacao == "pulada" and etapa != "testes")
                or (etapa == contada_no_estado and situacao in ("aguardando", "falhou"))):
            continue
        if situacao in EM_CURSO and encerrada:
            continue
        if situacao == "em_andamento":
            saida = com_etapa(saida, etapa, em)
            continue
        ultima = _ultima(saida, etapa)
        linha = saida[ultima] if ultima is not None else None
        if linha is not None and linha["situacao"] not in EM_CURSO:
            # Já terminou neste envio. Só completa a que foi dada como terminada antes de o relatório chegar.
            if linha.get("detalhe") or linha.get("duracao_ms") is not None:
                if situacao != "falhou" or linha["situacao"] == "falhou":
                    continue
                linha = None
        elif linha is not None and ultima is not None and ultima < _depois_da_espera(saida):
            linha = None  # aberta antes da espera: a de agora é outra vez
        if linha is None:
            linha = _por_no_lugar(saida, etapa, situacao, em)
        _completar(linha, etapa, situacao, dados, relatorio.get("testes"))
    return saida[-d.MAXIMO_NO_HISTORICO:]


def _completar(linha: dict[str, Any], etapa: str, situacao: str, dados: Mapping[str, Any], testes: Any) -> None:
    linha["situacao"] = situacao
    detalhe = str(dados.get("detalhe") or "")
    if etapa == "download":  # "18874368 bytes recebidos..." -> "18,0 MB recebidos..."
        detalhe = re.sub(r"^(\d+) bytes\b", lambda m: _tamanho(int(m[1])), detalhe)
        tentativas = dados.get("tentativas")
        if situacao == "concluida" and isinstance(tentativas, int) and tentativas > 1:
            detalhe = f"{detalhe} ({tentativas} tentativas)".strip()
    linha["detalhe"] = _cortar(detalhe) or None
    duracao = dados.get("duracao_ms")
    if situacao not in EM_CURSO and isinstance(duracao, int):
        linha["duracao_ms"] = duracao
    if etapa == "testes" and situacao not in EM_CURSO:
        itens = _sem_aprovar(testes)
        if itens:
            linha["itens"] = itens


def _sem_aprovar(testes: Any) -> list[str]:
    """Um texto por teste que não aprovou, os obrigatórios primeiro."""
    itens = [t for t in (testes.get("itens") if isinstance(testes, Mapping) else None) or []
             if isinstance(t, Mapping) and t.get("situacao") != "aprovado"]
    itens.sort(key=lambda t: not t.get("obrigatorio"))
    saida = []
    for t in itens[:MAXIMO_DE_TESTES]:
        motivo = str(t.get("erro") or t.get("obtido") or "não deu para conferir nesta máquina").strip()
        opcional = "" if t.get("obrigatorio") else " (opcional)"
        saida.append(f"{t.get('nome') or t.get('chave')}{opcional}: {motivo}"[:300])
    if len(itens) > MAXIMO_DE_TESTES:
        saida.append(f"e mais {len(itens) - MAXIMO_DE_TESTES}: veja em Implantação")
    return saida


def _tamanho(quantos: int) -> str:
    valor, unidade = float(quantos), "B"
    for proxima in ("KB", "MB", "GB"):
        if valor < 1024:
            break
        valor, unidade = valor / 1024, proxima
    return f"{quantos} B" if unidade == "B" else f"{valor:.1f} {unidade}".replace(".", ",")
