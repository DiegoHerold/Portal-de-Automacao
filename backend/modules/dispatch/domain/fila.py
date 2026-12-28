"""Regras da fila: ordem, previsão de início e término, escolha do próximo job e motivos.

Funções puras. A previsão e o despacho usam a MESMA ordem e a mesma escolha de máquina,
para o que a tela mostra não divergir do que acontece:

- Ordem: prioridade maior primeiro; depois a posição manual (quem tem vem antes); depois a
  ordem de chegada do lote; dentro do mesmo lote, a maior estimativa primeiro (os mais
  longos primeiro). Job sem estimativa vai depois dos que têm, dentro do lote.
- Cada job vai para a máquina compatível que fica livre antes. Job que precisa voltar para
  uma máquina (continuar de onde parou) só vai para ela.
- Máquinas em ordem de prioridade (17/12/2026, o Executar): o job só vai às máquinas da lista. Vai à
  primeira livre na ordem da pessoa; com todas ocupadas, espera e vai à que liberar antes (empate: a
  que vem antes na lista). No modo "aguardar a preferencial", só vai à primeira da lista.
- Prioridade (Crítica, Alta, Normal, Baixa) com envelhecimento: quem espera sobe um nível a cada 30 minutos,
  no máximo até Alta (nunca passa uma Crítica). Nada interrompe o que já está rodando.
- Tela: no máximo um job por máquina, somando agente e modo direto.
- Prazo na fila (ADR-085): conta só o tempo com máquina livre para o job; passou do limite, ele sai da fila.
- Nada é inventado: sem estimativa, a previsão fica vazia e diz o motivo.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Collection, Iterable, Mapping, Sequence

TELA = "interactive"

# Prioridade padrão da automação (Catalog: ``default_priority``) e o número que a fila ordena.
NIVEIS = {"critical": 100, "high": 50, "normal": 0, "low": -10}
NIVEIS_EM_ORDEM = (-10, 0, 50, 100)
ALTA = NIVEIS["high"]
ENVELHECER_A_CADA = timedelta(minutes=30)

# Motivos de "sem previsão" e de espera (texto na tela fica no Portal, com nomes).
SEM_HISTORICO = "sem_historico_etapa"
AGUARDANDO_SEM_PREVISAO = "aguardando_job_sem_previsao"
ACIMA_DA_ESTIMATIVA = "acima_da_estimativa"
MAQUINA_SEM_SINAL = "maquina_sem_sinal"
SESSAO_BLOQUEADA = "sessao_bloqueada"
SEM_MAQUINA_COMPATIVEL = "sem_maquina_compativel"
JOB_PERDIDO_NA_MAQUINA = "job_perdido_na_maquina"
MAQUINA_OCUPADA = "maquina_ocupada"
NENHUMA_HABILITADA = "nenhuma_maquina_habilitada"
VERSAO_NAO_PRONTA = "versao_nao_pronta"


@dataclass(frozen=True)
class JobNaFila:
    id: str
    pool: str
    prioridade: int
    lote: str
    enfileirado_em: datetime
    estimativa_s: float | None
    maquinas_compativeis: frozenset[str]
    posicao_manual: int | None = None
    maquina_obrigatoria: str | None = None
    motivos_estimativa: tuple[str, ...] = ()
    maquinas_em_ordem: tuple[str, ...] = ()   # a escolha da pessoa, a primeira é a preferida
    aguardar_preferida: bool = False          # modo "aguardar": só a primeira da lista
    prioridade_base: int | None = None        # a do pedido, antes do envelhecimento (``prioridade`` já é a efetiva)
    restrita: bool = False                    # há lista gravada: fora dela (ou com todas desabilitadas), não vai
    sem_a_versao: frozenset[str] = frozenset()  # o Agent recusaria: a implantação da versão não terminou nelas


@dataclass(frozen=True)
class EmExecucao:
    """Job rodando numa máquina, com o que falta (None = desconhecido)."""

    job_id: str
    pool: str
    restante_s: float | None
    motivo: str | None = None   # por que o restante é desconhecido


@dataclass(frozen=True)
class Maquina:
    id: str
    online: bool
    capacidade: dict[str, int]
    rodando: tuple[EmExecucao, ...] = ()
    sessao_bloqueada: bool = False
    job_perdido: bool = False


@dataclass(frozen=True)
class Previsao:
    job_id: str
    posicao: int
    maquina_id: str | None
    inicio: datetime | None
    fim: datetime | None
    motivos: tuple[str, ...] = ()
    aguardando: str | None = None   # job (rodando ou na fila) sem previsão que segura este início


@dataclass
class _Vaga:
    maquina: str
    livre_em: datetime | None
    motivos: tuple[str, ...] = field(default_factory=tuple)
    aguardando: str | None = None


def ordenar(jobs: Iterable[JobNaFila]) -> list[JobNaFila]:
    def chave(job: JobNaFila) -> tuple:
        return (
            -job.prioridade,
            job.posicao_manual is None,
            job.posicao_manual if job.posicao_manual is not None else 0,
            job.enfileirado_em,
            job.lote,
            job.estimativa_s is None,
            -(job.estimativa_s or 0.0),
            job.id,
        )

    return sorted(jobs, key=chave)


def nivel(prioridade_padrao: str | None) -> int:
    """O número da prioridade padrão (``critical``, ``high``, ``normal``, ``low``); desconhecida vale Normal."""
    return NIVEIS.get(str(prioridade_padrao or "normal"), 0)


def prioridade_efetiva(prioridade: int, enfileirado_em: datetime | None, agora: datetime) -> int:
    """Envelhecimento: um nível a cada 30 minutos na fila, até Alta. Alta e Crítica não mudam."""
    if prioridade >= ALTA or enfileirado_em is None:
        return prioridade
    desde = enfileirado_em if enfileirado_em.tzinfo is not None else enfileirado_em.replace(tzinfo=agora.tzinfo)
    passos = int(max((agora - desde).total_seconds(), 0) // ENVELHECER_A_CADA.total_seconds())
    if passos <= 0:
        return prioridade
    abaixo = [i for i, n in enumerate(NIVEIS_EM_ORDEM) if n <= prioridade]
    indice = (abaixo[-1] if abaixo else -1) + passos
    return max(prioridade, NIVEIS_EM_ORDEM[min(indice, NIVEIS_EM_ORDEM.index(ALTA))])


def alvos(job: JobNaFila) -> set[str]:
    """Para onde o job pode ir: a máquina obrigatória; senão as da lista que servem (no modo "aguardar", só a
    primeira); senão as compatíveis. Nunca a máquina em que a versão ainda não está pronta."""
    if job.maquina_obrigatoria:
        return {job.maquina_obrigatoria} - job.sem_a_versao
    if job.maquinas_em_ordem and job.aguardar_preferida:
        return {job.maquinas_em_ordem[0]} & set(job.maquinas_compativeis)
    if job.maquinas_em_ordem or job.restrita:
        return set(job.maquinas_em_ordem) & set(job.maquinas_compativeis)
    return set(job.maquinas_compativeis)


def _espera_a_versao(job: JobNaFila) -> bool:
    """O que falta é a versão ficar pronta numa máquina para onde o job iria."""
    if job.maquina_obrigatoria:
        return job.maquina_obrigatoria in job.sem_a_versao
    lista = job.maquinas_em_ordem[:1] if job.aguardar_preferida else job.maquinas_em_ordem
    return bool(job.sem_a_versao & set(lista) if lista else job.sem_a_versao)


def _ordem(job: JobNaFila, maquina_id: str) -> int:
    """A posição da máquina na lista da pessoa (fora da lista, ou sem lista: depois de todas)."""
    return job.maquinas_em_ordem.index(maquina_id) if maquina_id in job.maquinas_em_ordem else len(job.maquinas_em_ordem)


def disponivel(maquina: Maquina) -> bool:
    return maquina.online and not maquina.sessao_bloqueada and not maquina.job_perdido


def motivos_da_maquina(maquina: Maquina) -> tuple[str, ...]:
    motivos = []
    if not maquina.online:
        motivos.append(MAQUINA_SEM_SINAL)
    if maquina.sessao_bloqueada:
        motivos.append(SESSAO_BLOQUEADA)
    if maquina.job_perdido:
        motivos.append(JOB_PERDIDO_NA_MAQUINA)
    return tuple(motivos)


def _vagas(maquinas: Sequence[Maquina], agora: datetime) -> dict[str, list[_Vaga]]:
    """Vagas por pool em cada máquina disponível, com a hora em que cada uma fica livre."""
    vagas: dict[str, list[_Vaga]] = {}
    for maquina in maquinas:
        if not disponivel(maquina):
            continue
        for pool, capacidade in maquina.capacidade.items():
            if pool == TELA:
                capacidade = min(capacidade, 1)  # tela: uma por máquina, nos dois modos
            ocupadas = [r for r in maquina.rodando if r.pool == pool]
            for indice in range(max(capacidade, 0)):
                if indice < len(ocupadas):
                    r = ocupadas[indice]
                    if r.restante_s is None:
                        vaga = _Vaga(maquina.id, None, (r.motivo or AGUARDANDO_SEM_PREVISAO,), r.job_id)
                    else:
                        vaga = _Vaga(maquina.id, agora + timedelta(seconds=max(r.restante_s, 0.0)))
                else:
                    vaga = _Vaga(maquina.id, agora)
                vagas.setdefault(f"{maquina.id}|{pool}", []).append(vaga)
    return vagas


def prever(jobs: Iterable[JobNaFila], maquinas: Sequence[Maquina], agora: datetime) -> list[Previsao]:
    """Início e término previstos de cada job, na ordem da fila."""
    return _simular(jobs, maquinas, _vagas(maquinas, agora))


def prever_agendados(jobs: Iterable[JobNaFila], maquinas: Sequence[Maquina], agora: datetime,
                     agendados: Sequence[tuple[JobNaFila, datetime]]) -> dict[str, Previsao]:
    """A Agenda (28/12/2026): depois da fila de agora, as execuções agendadas em ordem de horário. Cada uma começa no
    horário dela ou quando a máquina para onde iria fica livre (o que vier depois) e ocupa a vaga pelo tempo previsto;
    a seguinte já conta com isso. Sem máquina conhecida ou sem estimativa: sem previsão (a Agenda usa o horário)."""
    vagas = _vagas(maquinas, agora)
    _simular(jobs, maquinas, vagas)
    saida: dict[str, Previsao] = {}
    for job, quando in sorted(agendados, key=lambda a: (a[1], a[0].id)):
        candidatas = [v for m in sorted(alvos(job)) for v in vagas.get(f"{m}|{job.pool}", []) if v.livre_em is not None]
        if not candidatas or job.estimativa_s is None:
            saida[job.id] = Previsao(job.id, 0, None, None, None)
            continue
        vaga = min(candidatas, key=lambda v: (max(v.livre_em, quando), _ordem(job, v.maquina), v.maquina))  # type: ignore[type-var]
        inicio = max(vaga.livre_em, quando)  # type: ignore[type-var]
        fim = inicio + timedelta(seconds=job.estimativa_s)
        vaga.livre_em = fim
        saida[job.id] = Previsao(job.id, 0, vaga.maquina, inicio, fim)
    return saida


def _simular(jobs: Iterable[JobNaFila], maquinas: Sequence[Maquina], vagas: dict[str, list[_Vaga]]) -> list[Previsao]:
    """A fila na ordem, ocupando as vagas (``vagas`` termina com a hora em que cada uma fica livre)."""
    por_id = {m.id: m for m in maquinas}
    previsoes: list[Previsao] = []
    for posicao, job in enumerate(ordenar(jobs), 1):
        destinos = alvos(job)
        candidatas = [v for m in sorted(destinos) for v in vagas.get(f"{m}|{job.pool}", [])]
        if not candidatas:
            existentes = [por_id[m] for m in sorted(destinos) if m in por_id]
            motivos = tuple(dict.fromkeys(x for m in existentes for x in motivos_da_maquina(m))) or (
                (NENHUMA_HABILITADA,) if job.restrita and not job.maquinas_em_ordem
                else (VERSAO_NAO_PRONTA,) if _espera_a_versao(job) else (SEM_MAQUINA_COMPATIVEL,))
            previsoes.append(Previsao(job.id, posicao, None, None, None, motivos))
            continue
        conhecidas = [v for v in candidatas if v.livre_em is not None]
        if conhecidas:
            vaga = min(conhecidas, key=lambda v: (v.livre_em, _ordem(job, v.maquina), v.maquina))
        else:
            vaga = min(candidatas, key=lambda v: (_ordem(job, v.maquina), v.maquina))
        inicio = vaga.livre_em
        motivos = tuple(dict.fromkeys((*vaga.motivos, *job.motivos_estimativa)))
        fim = inicio + timedelta(seconds=job.estimativa_s) if inicio is not None and job.estimativa_s is not None else None
        previsoes.append(Previsao(job.id, posicao, vaga.maquina, inicio, fim, motivos,
                                  vaga.aguardando if inicio is None else None))
        # A vaga passa a ficar livre quando este job terminar (ou em hora desconhecida).
        vaga.livre_em = fim
        vaga.motivos = () if fim is not None else ((AGUARDANDO_SEM_PREVISAO,) if job.estimativa_s is None else vaga.motivos)
        vaga.aguardando = None if fim is not None else (job.id if job.estimativa_s is None else vaga.aguardando)
    return previsoes


def proximo_job(maquina: Maquina, pool: str, jobs: Iterable[JobNaFila],
                livres: Collection[str] = ()) -> JobNaFila | None:
    """O despacho: a máquina com vaga livre pega o primeiro job compatível na ordem da fila.

    ``livres``: as máquinas com vaga livre neste pool agora. Job com máquinas em ordem fica para a que
    vem antes na lista quando ela também está livre (esta máquina o pega quando as anteriores estão ocupadas)."""
    if not disponivel(maquina) or vagas_livres(maquina, pool) <= 0:
        return None
    for job in ordenar(jobs):
        if job.pool != pool or maquina.id not in alvos(job):
            continue
        if job.maquinas_em_ordem and not job.maquina_obrigatoria:
            antes = job.maquinas_em_ordem[:_ordem(job, maquina.id)]
            if any(m in livres and m in job.maquinas_compativeis for m in antes):
                continue
        return job
    return None


def preferencial(job: JobNaFila) -> str | None:
    """A máquina preferencial do job: a primeira da lista (sem lista, nenhuma)."""
    return job.maquinas_em_ordem[0] if job.maquinas_em_ordem and not job.maquina_obrigatoria else None


def motivo_do_desvio(job: JobNaFila, usada: str, maquinas: Mapping[str, Maquina]) -> str | None:
    """Por que o job foi para uma alternativa e não para a preferencial (``None``: foi para ela, ou não há lista)."""
    escolhida = preferencial(job)
    if escolhida is None or escolhida == usada:
        return None
    maquina = maquinas.get(escolhida)
    if escolhida in job.sem_a_versao:
        return "preferencial_sem_a_versao"
    if maquina is None or escolhida not in job.maquinas_compativeis:
        return "preferencial_nao_apta"
    if not maquina.online:
        return "preferencial_sem_sinal"
    if maquina.sessao_bloqueada:
        return "preferencial_sessao_bloqueada"
    if maquina.job_perdido:
        return "preferencial_com_job_perdido"
    if vagas_livres(maquina, job.pool) <= 0:
        return "preferencial_ocupada"
    return "preferencial_indisponivel"


def vagas_livres(maquina: Maquina, pool: str) -> int:
    capacidade = maquina.capacidade.get(pool, 0)
    if pool == TELA:
        capacidade = min(capacidade, 1)  # tela: uma por máquina, nos dois modos
    return capacidade - sum(1 for r in maquina.rodando if r.pool == pool)


def chave_de_duplicata(automation_id: int, itens: Iterable[str], parametros: dict[str, Any],
                       *, maquina: str | None = None) -> str:
    """A deduplicação considera a automação, os itens, os parâmetros e o destino."""
    pedido = {"a": automation_id, "i": sorted(set(itens)), "p": parametros}
    if maquina is not None:
        pedido["m"] = maquina
    texto = json.dumps(pedido,
                       sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def agrupar(itens: Sequence[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Um job por grupo, na ordem em que o primeiro item de cada grupo apareceu. Item sem
    grupo é um grupo dele mesmo. O líder (item cuja chave é o grupo) vai primeiro."""
    grupos: dict[str, list[dict[str, Any]]] = {}
    for item in itens:
        grupo = str(item.get("grupo") or item["chave"])
        grupos.setdefault(grupo, []).append(item)
    saida = []
    for grupo, membros in grupos.items():
        lider = [m for m in membros if str(m["chave"]) == grupo]
        saida.append(lider + [m for m in membros if str(m["chave"]) != grupo])
    return saida


def pode_repetir_sozinho(pool: str, seguro_repetir: bool) -> bool:
    """Tela nunca repete sozinha, a menos que o manifesto declare que é seguro."""
    return pool != TELA or seguro_repetir


def maquina_da_retomada(maquina_anterior: str | None, estado_central: bool) -> str | None:
    """Continuar de onde parou volta para a mesma máquina, salvo estado central."""
    return None if estado_central else maquina_anterior


# ---------------------------------------------------------------------- volta para a fila (modo agente)

ESCOPO_TRAVA_DE_TELA = "maquina_tela"
# Espera antes de a fila tentar de novo um job que o Agent recusou, cuja oferta venceu ou que nenhum
# Agent pôde receber: cresce a cada volta, para não reenviar na hora para a mesma máquina.
ESPERAS_DE_VOLTA_S = (5, 15, 30, 60, 120, 300)


def requisitos_sem_destino(requisitos: dict[str, Any] | None) -> dict[str, Any]:
    """Os requisitos do job sem a máquina e o Agent escolhidos pela fila e sem a trava de tela dela."""
    saida = dict(requisitos or {})
    saida.pop("dispatch", None)
    saida["exclusive_resources"] = [r for r in saida.get("exclusive_resources") or []
                                    if not (isinstance(r, dict) and r.get("scope") == ESCOPO_TRAVA_DE_TELA)]
    return saida


def espera_para_voltar(voltas: int) -> timedelta:
    """Quanto o job espera na fila antes de ser entregue de novo (``voltas``: quantas vezes já foi)."""
    return timedelta(seconds=ESPERAS_DE_VOLTA_S[min(max(voltas, 0), len(ESPERAS_DE_VOLTA_S) - 1)])


# ---------------------------------------------------------------------- prazo na fila (ADR-085)

# Onde o job guarda quanto já esperou com máquina livre: {"acumulado_s": segundos, "em": última conferência}.
ESPERA_COM_MAQUINA_LIVRE = "espera_com_maquina_livre"
PRAZO_NA_FILA = "prazo_na_fila"
# O despacho roda a cada 5 s, mas só grava de tempos em tempos. Um intervalo maior que a lacuna quer dizer que o
# Portal ficou parado (ou que o job estava numa máquina): esse tempo não conta.
ANOTAR_A_CADA_S = 30.0
LACUNA_MAXIMA_S = 120.0
# Começo do motivo de quem saiu da fila pelo prazo: os avisos e a tela do Operator o reconhecem por ele.
NAO_COMECOU_A_TEMPO = "Não começou a tempo"


def destinos_do_prazo(job: JobNaFila, sem_os_dados: Collection[str] = ()) -> set[str]:
    """As máquinas que, livres, fazem o prazo contar: para onde o job pode ir. Se só falta a versão ficar pronta,
    as que a esperam (uma máquina sem a versão não conta enquanto o job tem outra para onde ir)."""
    prontas = alvos(job)
    if prontas:
        return prontas
    esperadas = job.sem_a_versao - frozenset(sem_os_dados)
    return alvos(replace(job, maquinas_compativeis=job.maquinas_compativeis | esperadas,
                         sem_a_versao=job.sem_a_versao - esperadas))


def contar_espera(anotada: Mapping[str, Any] | None, livre: bool, agora: datetime) -> tuple[float, dict[str, Any] | None]:
    """Quanto o job já esperou com máquina livre e o que gravar nele (``None``: nada a gravar agora).

    O tempo soma: máquina ocupada ou sem sinal só pausa a conta."""
    anotada = anotada or {}
    acumulado = float(anotada.get("acumulado_s") or 0.0)
    em = datetime.fromisoformat(anotada["em"]) if anotada.get("em") else None
    passou = max((agora - em).total_seconds(), 0.0) if em is not None else 0.0
    total = acumulado + (passou if passou <= LACUNA_MAXIMA_S else 0.0)
    if livre:
        gravar = em is None or passou >= ANOTAR_A_CADA_S
        return total, {"acumulado_s": round(total, 1), "em": agora.isoformat()} if gravar else None
    return total, {"acumulado_s": round(total, 1), "em": None} if em is not None else None


def sem_a_espera(requisitos: dict[str, Any] | None) -> dict[str, Any]:
    """Os requisitos do job que começou a rodar: se ele voltar para a fila, o prazo conta do zero."""
    return {k: v for k, v in (requisitos or {}).items() if k != ESPERA_COM_MAQUINA_LIVRE}


def pronto_para_entregar(disponivel_em: datetime | None, agora: datetime) -> bool:
    """Job que voltou para a fila com espera só é entregue depois dela."""
    if disponivel_em is None:
        return True
    a = disponivel_em if disponivel_em.tzinfo is not None else disponivel_em.replace(tzinfo=agora.tzinfo)
    return a <= agora
