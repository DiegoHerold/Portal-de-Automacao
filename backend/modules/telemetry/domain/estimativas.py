"""Regras de estimativa de tempo (validadas na Integração Contábil).

Funções puras: recebem o histórico já lido e devolvem a estimativa com a base de onde
ela veio. Nenhuma regra inventa número.

1. Cada item tem o seu histórico. Item sem nenhum histórico próprio daquela etapa usa a mediana dos outros itens
   da automação (22/12/2026, ADR-092): é menos preciso que o próprio, e a base diz isso.
2. Etapa = mediana das 5 últimas execuções concluídas daquela etapa, naquele item,
   naquela automação.
3. Etapa por tarefa = segundos por tarefa x tarefas restantes (na retomada, só o que falta).
4. Etapa com erro ou interrompida fica no histórico, mas não é base.
5. Etapa sem item usa todas as execuções da automação.
6. Mudou a configuração que altera o trabalho do item: a base zera.
7. Pausas (reinício, espera externa) ficam fora da duração.
8. A base de uma execução é só o que terminou antes dela.
9. Sem base: sem número, com o motivo, e fora da soma.
10. Job = soma das etapas; execução = soma dos jobs.
11. Toda estimativa diz de onde veio.
12. A execução inteira (Histórico, Agenda, Fila, quanto falta; 28/12/2026, ADR-098), aprendida das últimas 10
    execuções que deram certo: preparação (do início ao primeiro item) + os itens divididos pelas janelas +
    encerramento (do último item ao fim). Cada item vale a mediana das 5 últimas vezes dele (item novo: o tempo típico
    de um item); a quantidade de janelas, a máquina e o aproveitamento das janelas corrigem o tempo de um item.
    Sem o tempo de cada item (execução antiga): segundos por item da execução vezes os itens, dividido pelas janelas.
    Sem dizer quantos itens: a mediana dos itens dessas execuções e as janelas da mais recente.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Iterable, Sequence

AMOSTRAS = 5
AMOSTRAS_DE_OUTROS = 20  # regra 1: itens diferentes variam mais, a mediana pede mais amostras
SUCESSO = ("succeeded", "partially_succeeded")

SEM_HISTORICO = "sem_historico_etapa"
CONFIGURACAO_MUDOU = "configuracao_mudou"


@dataclass(frozen=True)
class EtapaDeclarada:
    """Etapa do manifesto, na ordem em que roda."""

    chave: str
    nome: str
    por_item: bool = True
    por_tarefa: bool = False


@dataclass(frozen=True)
class Medicao:
    """Uma parte de uma etapa medida numa tentativa (step_runs)."""

    execution_id: str
    automation_id: int
    etapa: str
    item: str | None
    assinatura: str
    situacao: str            # ok | erro | interrompida | executando
    tarefas: int
    duracao_s: float          # já sem as pausas (regra 7)
    fim: datetime | None


@dataclass(frozen=True)
class Base:
    tipo: str                 # "item" | "automacao"
    amostras: int

    def texto(self) -> str:
        if self.tipo == "outros_itens":
            return f"mediana de {self.amostras} item(ns) da automação (este item ainda não tem histórico)"
        if self.tipo == "execucoes":
            de = f"últimas {self.amostras} execuções" if self.amostras != 1 else "última execução"
            return f"aprendido das {de} que deram certo"
        alvo = {"item": "do item", "automacao": "da automação"}[self.tipo]
        return f"últimas {self.amostras} execuções {alvo}" if self.amostras != 1 else f"última execução {alvo}"


@dataclass(frozen=True)
class EstimativaEtapa:
    etapa: str
    item: str | None
    segundos: float | None
    base: Base | None
    motivo: str | None = None
    segundos_por_tarefa: float | None = None
    tarefas_restantes: int | None = None
    tarefas_origem: str | None = None  # declaradas | ultima_execucao


@dataclass(frozen=True)
class EstimativaSoma:
    """Soma de etapas (job) ou de jobs (execução). ``segundos`` é o mínimo conhecido
    quando ``sem_base`` > 0: as partes sem base ficam fora da soma, nunca viram zero."""

    segundos: float | None
    sem_base: int
    total: int
    partes: tuple = field(default_factory=tuple)

    @property
    def completa(self) -> bool:
        return self.sem_base == 0 and self.segundos is not None


def duracao_liquida(inicio: datetime, fim: datetime,
                    pausas: Iterable[tuple[datetime, datetime | None]]) -> tuple[float, float]:
    """Regra 7: (duração sem as pausas, segundos de pausa) da etapa entre ``inicio`` e ``fim``.

    Só conta a parte de cada pausa que cai dentro da etapa; pausas sobrepostas não são
    descontadas duas vezes; pausa ainda aberta vai até o ``fim``."""
    trechos = sorted((max(a, inicio), min(b or fim, fim)) for a, b in pausas)
    pausado = 0.0
    atual_ini: datetime | None = None
    atual_fim: datetime | None = None
    for a, b in trechos:
        if b <= a:
            continue
        if atual_fim is None or a > atual_fim:
            if atual_fim is not None:
                pausado += (atual_fim - atual_ini).total_seconds()
            atual_ini, atual_fim = a, b
        elif b > atual_fim:
            atual_fim = b
    if atual_fim is not None:
        pausado += (atual_fim - atual_ini).total_seconds()
    bruta = max((fim - inicio).total_seconds(), 0.0)
    return max(bruta - pausado, 0.0), pausado


def itens_ao_mesmo_tempo(etapas: Iterable[tuple[str, datetime, datetime | None]], agora: datetime) -> int:
    """Quantos itens esta tentativa chegou a tratar ao mesmo tempo (1: um de cada vez). Cada etapa: (item, início,
    fim; ``None`` ainda aberta)."""
    trechos: dict[str, tuple[datetime, datetime]] = {}
    for item, inicio, fim in etapas:
        a, b = trechos.get(item, (inicio, fim or agora))
        trechos[item] = (min(a, inicio), max(b, fim or agora))
    # No mesmo instante, primeiro o que termina: um item logo depois do outro não conta como juntos.
    pontos = sorted([(a, 1) for a, b in trechos.values() if b > a] + [(b, -1) for a, b in trechos.values() if b > a])
    juntos = maior = 0
    for _, passo in pontos:
        juntos += passo
        maior = max(maior, juntos)
    return max(maior, 1)


def execucoes_concluidas(medicoes: Iterable[Medicao]) -> list[tuple[datetime, float, int]]:
    """Junta as partes de cada execução (retomada) numa execução só (decisão 7).

    A execução conta se a etapa foi concluída: a última parte terminou ``ok``. As partes
    anteriores, mesmo com erro ou interrompidas, entram na soma, porque foram trabalho
    daquela execução. Se a última parte não terminou ``ok``, ou alguma parte ainda está
    aberta, a execução fica fora da base (regra 4).
    Devolve (fim, segundos, tarefas) da mais recente para a mais antiga."""
    por_execucao: dict[str, list[Medicao]] = {}
    for medicao in medicoes:
        por_execucao.setdefault(medicao.execution_id, []).append(medicao)
    concluidas = []
    for partes in por_execucao.values():
        if any(p.fim is None for p in partes):
            continue
        ultima = max(partes, key=lambda p: p.fim)
        if ultima.situacao != "ok":
            continue
        concluidas.append((ultima.fim, sum(p.duracao_s for p in partes), sum(p.tarefas for p in partes)))
    concluidas.sort(key=lambda c: c[0], reverse=True)
    return concluidas


def estimar_etapa(etapa: EtapaDeclarada, automation_id: int, item: str | None, assinatura: str,
                  historico: Sequence[Medicao], corte: datetime, tarefas_restantes: int | None = None,
                  execucao_atual: str | None = None) -> EstimativaEtapa:
    """Estimativa de uma etapa para um item, com base só no que terminou antes de ``corte``."""
    alvo = item if etapa.por_item else None
    validas = [
        m for m in historico
        if m.automation_id == automation_id and m.etapa == etapa.chave
        and m.execution_id != execucao_atual
        and (not etapa.por_item or m.item == item)
        and m.fim is not None and m.fim < corte
    ]
    if etapa.por_item and validas:
        mesma_configuracao = [m for m in validas if m.assinatura == assinatura]
        if not mesma_configuracao:
            motivo = CONFIGURACAO_MUDOU if execucoes_concluidas(validas) else SEM_HISTORICO
            return EstimativaEtapa(etapa.chave, alvo, None, None, motivo)
        validas = mesma_configuracao

    ultimas = execucoes_concluidas(validas)[:AMOSTRAS]
    tipo = "item" if etapa.por_item else "automacao"
    if not ultimas and etapa.por_item and not validas:
        # Regra 1: nenhum histórico deste item nesta etapa; vale o dos outros itens.
        outros = [m for m in historico if m.automation_id == automation_id and m.etapa == etapa.chave
                  and m.execution_id != execucao_atual and m.item != item and m.fim is not None and m.fim < corte]
        ultimas, tipo = _concluidas_por_item(outros)[:AMOSTRAS_DE_OUTROS], "outros_itens"
    if not ultimas:
        return EstimativaEtapa(etapa.chave, alvo, None, None, SEM_HISTORICO)
    base = Base(tipo, len(ultimas))

    if not etapa.por_tarefa:
        return EstimativaEtapa(etapa.chave, alvo, median(s for _, s, _ in ultimas), base)

    com_tarefas = [(s, t) for _, s, t in ultimas if t > 0]
    if not com_tarefas:
        return EstimativaEtapa(etapa.chave, alvo, None, None, SEM_HISTORICO)
    por_tarefa = median(s / t for s, t in com_tarefas)
    base = Base(base.tipo, len(com_tarefas))
    origem = "declaradas"
    if tarefas_restantes is None:
        # Antes de a automação declarar, vale a quantidade da última execução deste mesmo item (ou do último item).
        tarefas_restantes, origem = com_tarefas[0][1], "ultima_execucao"
    restantes = max(tarefas_restantes, 0)
    return EstimativaEtapa(etapa.chave, alvo, por_tarefa * restantes, base, None, por_tarefa, restantes, origem)


def _concluidas_por_item(medicoes: Iterable[Medicao]) -> list[tuple[datetime, float, int]]:
    """Como ``execucoes_concluidas``, mas cada par execução e item conta uma vez (vários itens na mesma execução)."""
    grupos: dict[tuple[str, str | None], list[Medicao]] = {}
    for medicao in medicoes:
        grupos.setdefault((medicao.execution_id, medicao.item), []).append(medicao)
    concluidas = [c for partes in grupos.values() for c in execucoes_concluidas(partes)]
    concluidas.sort(key=lambda c: c[0], reverse=True)
    return concluidas


@dataclass(frozen=True)
class ResumoDeExecucao:
    """Uma execução terminada, para o tempo da execução inteira (regra 12)."""

    execution_id: str
    situacao: str
    inicio: datetime
    fim: datetime
    duracao_s: float          # do início ao fim, como no relógio
    pausado_s: float          # esperando uma pessoa, reinício: fora da estimativa (regra 7)
    itens: int                # itens que a execução chegou a começar
    itens_ok: int = 0
    itens_erro: int = 0
    janelas: int = 1
    # 28/12/2026 (ADR-098): o que a previsão aprende de cada execução.
    maquina: str | None = None                    # id da máquina em que rodou
    antes_s: float | None = None                  # do início ao primeiro item (abrir o programa, login), sem pausas
    itens_s: float | None = None                  # do primeiro item ao fim do último, sem as pausas que param tudo
    depois_s: float | None = None                 # do fim do último item ao fim (relatório, e-mail)
    duracoes: tuple[tuple[str, float], ...] = ()  # (item, quanto ele ocupou uma janela), só os que terminaram

    @property
    def liquida_s(self) -> float:
        return max(self.duracao_s - self.pausado_s, 0.0)

    @property
    def por_item_s(self) -> float | None:
        """Quanto um item ocupa uma janela: medido item a item quando há; senão, com 3 janelas, 3 itens andam juntos."""
        if self.duracoes:
            return sum(d for _, d in self.duracoes) / len(self.duracoes)
        return self.liquida_s * self.janelas / self.itens if self.itens else None

    @property
    def aproveitamento(self) -> float | None:
        """Quanto as janelas ficaram ocupadas: 1 = sempre um item em cada; 1,2 = 20% a mais (a troca de um item para o
        outro, janela parada). Só conta com itens bastantes para encher as janelas duas vezes."""
        soma = sum(d for _, d in self.duracoes)
        if self.itens_s is None or soma <= 0 or len(self.duracoes) < 2 * self.janelas:
            return None
        return min(max(self.itens_s * self.janelas / soma, 1.0), 3.0)


@dataclass(frozen=True)
class EstimativaDaExecucao:
    segundos: float | None
    por_item_s: float | None
    itens: int | None
    janelas: int
    amostras: int
    base: str                 # aprendida | por_item | execucao | sem_historico
    # 28/12/2026 (ADR-098): de onde vem cada parte, para a tela explicar.
    antes_s: float | None = None
    itens_s: float | None = None
    depois_s: float | None = None
    aproveitamento: float = 1.0
    maquina: str | None = None
    fator_maquina: float | None = None   # 1,15: a máquina costuma levar 15% a mais que as outras
    com_tempo_proprio: int = 0           # itens com histórico próprio (o resto usa o tempo típico de um item)
    ritmo_das_janelas: str | None = None  # medido | suposto (nenhuma execução com essa quantidade de janelas)
    por_chave: tuple[tuple[str, float], ...] = ()

    def texto(self) -> str:
        if self.base == "sem_historico":
            return "sem execução que tenha dado certo para medir"
        de = f"últimas {self.amostras} execuções" if self.amostras != 1 else "última execução"
        if self.base == "aprendida":
            return f"aprendido das {de} que deram certo"
        return f"tempo por item das {de}" if self.base == "por_item" else de

    def congelada(self) -> dict[str, object]:
        """O que fica guardado no início da execução para calcular quanto falta enquanto ela roda."""
        return {"etapa": ETAPA_DA_EXECUCAO, "item": None, "segundos": self.segundos, "base": {"tipo": "execucoes",
                "amostras": self.amostras}, "motivo": None, "antes_s": self.antes_s, "depois_s": self.depois_s,
                "por_item_s": self.por_item_s, "itens": self.itens, "janelas": self.janelas,
                "aproveitamento": self.aproveitamento, "por_chave": dict(self.por_chave)}


ETAPA_DA_EXECUCAO = "__execucao"
AMOSTRAS_DO_APRENDIZADO = 10


def estimar_execucao(resumos: Sequence[ResumoDeExecucao], itens: int | None = None, janelas: int | None = None,
                     chaves: Sequence[str] | None = None, maquina: str | None = None) -> EstimativaDaExecucao:
    """Regra 12. ``chaves``: os itens que vão rodar (cada um com o seu tempo); ``itens``: só quantos; nenhum dos dois:
    a mediana dos itens das últimas que deram certo. ``janelas`` vazio: as da mais recente. ``maquina``: o id da
    máquina, quando se sabe onde vai rodar."""
    boas = sorted((r for r in resumos if r.situacao in SUCESSO), key=lambda r: r.fim, reverse=True)
    aprendida = _aprender(boas, itens, janelas, chaves, maquina)
    if aprendida is not None:
        return aprendida
    if itens is None and chaves is not None:
        itens = len(chaves)
    com_itens = [r for r in boas if r.itens > 0][:AMOSTRAS]
    if com_itens:
        por_item = median(r.por_item_s for r in com_itens)  # type: ignore[type-var]
        quantos = round(median(r.itens for r in com_itens)) if itens is None else max(itens, 0)
        juntas = max(1, min(janelas or com_itens[0].janelas, quantos or 1))
        return EstimativaDaExecucao(por_item * quantos / juntas, por_item, quantos, juntas, len(com_itens), "por_item")
    ultimas = boas[:AMOSTRAS]
    if ultimas:
        return EstimativaDaExecucao(median(r.liquida_s for r in ultimas), None, None, 1, len(ultimas), "execucao")
    return EstimativaDaExecucao(None, None, itens, max(janelas or 1, 1), 0, "sem_historico")


def _media(r: ResumoDeExecucao) -> float:
    return sum(d for _, d in r.duracoes) / len(r.duracoes)


def _aprender(boas: Sequence[ResumoDeExecucao], itens: int | None, janelas: int | None,
              chaves: Sequence[str] | None, maquina: str | None) -> EstimativaDaExecucao | None:
    """Regra 12 com o tempo de cada item medido (ADR-098): preparação + itens divididos pelas janelas + encerramento.

    - Cada item usa a mediana das 5 últimas vezes dele; item novo, o tempo típico de um item.
    - Mais janelas disputam a mesma máquina: o tempo de um item é medido com cada quantidade de janelas, e uma
      amostra de outra quantidade é corrigida por essa diferença.
    - A máquina: quanto ela costuma levar a mais ou a menos que as outras, com as janelas igualadas.
    - O aproveitamento das janelas (a troca de um item para o outro) vem das execuções com as mesmas janelas.
    """
    medidas = [r for r in boas if r.duracoes and r.itens_s is not None][:AMOSTRAS_DO_APRENDIZADO]
    if not medidas:
        return None
    juntas = max(1, janelas or medidas[0].janelas)
    ritmo = {jj: median(_media(r) for r in medidas if r.janelas == jj) for jj in {r.janelas for r in medidas}}

    def para_as_janelas(r: ResumoDeExecucao) -> float:
        return ritmo[juntas] / ritmo[r.janelas] if juntas in ritmo and ritmo[r.janelas] > 0 else 1.0

    fator: float | None = None
    if maquina is not None:
        na = [_media(r) * para_as_janelas(r) for r in medidas if r.maquina == maquina]
        fora = [_media(r) * para_as_janelas(r) for r in medidas if r.maquina != maquina]
        if na and fora and median(fora) > 0:
            fator = min(max(median(na) / median(fora), 0.5), 2.0)

    def ajuste(r: ResumoDeExecucao) -> float:
        return para_as_janelas(r) * (fator if fator is not None and r.maquina != maquina else 1.0)

    por_chave: dict[str, list[float]] = {}
    for r in medidas:
        a = ajuste(r)
        for chave, d in r.duracoes:
            amostras = por_chave.setdefault(chave, [])
            if len(amostras) < AMOSTRAS:
                amostras.append(d * a)
    padrao = median(_media(r) * ajuste(r) for r in medidas)
    if chaves is not None:
        tempos = tuple((c, median(por_chave[c]) if c in por_chave else padrao) for c in dict.fromkeys(chaves))
        quantos, proprios = len(tempos), sum(1 for c, _ in tempos if c in por_chave)
        soma, maior = sum(t for _, t in tempos), max((t for _, t in tempos), default=0.0)
    else:
        quantos = max(itens, 0) if itens is not None else round(median(r.itens for r in medidas[:AMOSTRAS]))
        tempos, proprios = (), 0
        soma, maior = padrao * quantos, padrao if quantos else 0.0
    aproveitamentos = ([r.aproveitamento for r in medidas if r.janelas == juntas and r.aproveitamento is not None]
                       or [r.aproveitamento for r in medidas if r.aproveitamento is not None])
    aproveitamento = median(aproveitamentos) if aproveitamentos else 1.0  # type: ignore[type-var]
    # Cada item com a sua janela (menos itens que janelas): o mais demorado manda, sem troca de item.
    parte_itens = (maior if quantos <= juntas else max(soma * aproveitamento / juntas, maior)) if quantos else 0.0
    na_maquina = [r for r in medidas if maquina is not None and r.maquina == maquina]
    fixas = na_maquina if len(na_maquina) >= 2 else medidas
    antes = median(r.antes_s or 0.0 for r in fixas)
    depois = median(r.depois_s or 0.0 for r in fixas)
    return EstimativaDaExecucao(antes + parte_itens + depois, padrao, quantos, juntas, len(medidas), "aprendida",
                                antes, parte_itens, depois, aproveitamento, maquina, fator, proprios,
                                "medido" if juntas in ritmo else "suposto", tempos)


def falta_pela_execucao(prevista: dict, itens: Iterable[tuple[str, datetime | None, datetime | None]],
                        inicio: datetime, agora: datetime) -> float | None:
    """Quanto falta de um job rodando, pela previsão aprendida congelada no início e pelos itens: os que ainda não
    começaram contam inteiros, os que estão rodando contam o que falta deles, divididos pelas janelas. ``None``: já
    passou do previsto."""
    itens = list(itens)
    if not prevista.get("itens") and not prevista.get("por_chave") and not itens:
        falta = float(prevista.get("segundos") or 0.0) - max((agora - inicio).total_seconds(), 0.0)
        return falta if falta > 0 else None
    por_chave = {str(k): float(v) for k, v in (prevista.get("por_chave") or {}).items()}
    padrao = float(prevista.get("por_item_s") or 0.0)
    janelas = max(int(prevista.get("janelas") or 1), 1)
    aproveitamento = float(prevista.get("aproveitamento") or 1.0)
    estado: dict[str, tuple[datetime | None, datetime | None]] = {}
    for chave, comecou, terminou in itens:
        estado[chave] = (comecou, terminou) if comecou is not None or chave not in estado else estado[chave]
    tempo = lambda k: por_chave.get(k, padrao)  # noqa: E731
    conhecidas = list(dict.fromkeys([*por_chave, *estado]))
    pendentes = [k for k in conhecidas if estado.get(k, (None, None))[0] is None]
    rodando = [k for k in conhecidas if estado.get(k, (None, None))[0] is not None and estado[k][1] is None]
    sem_chave = max(int(prevista.get("itens") or 0) - len(conhecidas), 0)
    restos = [max(tempo(k) - (agora - estado[k][0]).total_seconds(), 0.0) for k in rodando]  # type: ignore[operator]
    soma = sum(tempo(k) for k in pendentes) + sem_chave * padrao + sum(restos)
    abertas = len(pendentes) + len(rodando) + sem_chave
    maior = max(max(restos, default=0.0), max((tempo(k) for k in pendentes), default=padrao if sem_chave else 0.0))
    parte_itens = (maior if abertas <= janelas else max(soma * aproveitamento / janelas, maior)) if abertas else 0.0
    comecados = [(a, b) for a, b in estado.values() if a is not None]
    antes = 0.0 if comecados else max(float(prevista.get("antes_s") or 0.0) - (agora - inicio).total_seconds(), 0.0)
    depois = float(prevista.get("depois_s") or 0.0)
    if not abertas and comecados:
        ultimo = max((b for _, b in comecados if b is not None), default=agora)
        depois = max(depois - (agora - ultimo).total_seconds(), 0.0)
    falta = antes + parte_itens + depois
    return falta if falta > 0 else None


def somar(partes: Sequence[EstimativaEtapa | EstimativaSoma]) -> EstimativaSoma:
    """Regra 10: soma o que tem base; o que não tem fica fora e é contado (em etapas)."""
    conhecidas = [p.segundos for p in partes if p.segundos is not None]
    sem_base = total = 0
    for parte in partes:
        if isinstance(parte, EstimativaSoma):
            sem_base += parte.sem_base
            total += parte.total
        else:
            total += 1
            sem_base += parte.segundos is None
    return EstimativaSoma(sum(conhecidas) if conhecidas else None, sem_base, total, tuple(partes))
