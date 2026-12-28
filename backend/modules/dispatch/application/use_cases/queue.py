"""Fila: o que está esperando, por quê, onde e quando deve começar; e o despacho.

Previsão e despacho usam as mesmas regras (``modules.dispatch.domain.fila``). A
estimativa de cada job vem do histórico do Telemetry (regras das estimativas), sem
inventar número.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Callable
from uuid import uuid4

from modules.dispatch.domain.fila import (
    ACIMA_DA_ESTIMATIVA,
    AGUARDANDO_SEM_PREVISAO,
    ESPERA_COM_MAQUINA_LIVRE,
    NAO_COMECOU_A_TEMPO,
    PRAZO_NA_FILA,
    TELA,
    VERSAO_NAO_PRONTA,
    EmExecucao,
    JobNaFila,
    Maquina,
    alvos,
    contar_espera,
    destinos_do_prazo,
    disponivel,
    motivo_do_desvio,
    preferencial,
    prever,
    prever_agendados,
    prioridade_efetiva,
    pronto_para_entregar,
    proximo_job,
    requisitos_sem_destino,
    vagas_livres,
)

TEXTOS = {
    "sem_historico_etapa": "rodando pela primeira vez, sem histórico de estimativas",
    "configuracao_mudou": "a configuração que muda o trabalho do item mudou",
    AGUARDANDO_SEM_PREVISAO: "aguardando o término de um job que não tem previsão",
    ACIMA_DA_ESTIMATIVA: "o job atual da máquina já passou da estimativa",
    "maquina_sem_sinal": "máquina sem sinal",
    "sessao_bloqueada": "sessão do Windows bloqueada",
    "sem_maquina_compativel": "nenhuma máquina tem esta automação",
    "nenhuma_maquina_habilitada": "nenhuma máquina habilitada para esta automação (Técnico › Como roda)",
    VERSAO_NAO_PRONTA: "a versão ainda não está pronta em nenhuma máquina que pode receber este job: "
                       "acompanhe em Automações › Técnico › Distribuições",
    "job_perdido_na_maquina": "a máquina tem um job perdido aguardando decisão",
    "versao_sem_assinatura": "a versão não tem assinatura válida: não vai a um Agent até ser assinada em Automações > Técnico",
    # Por que o job foi para uma alternativa (o rastro do despacho, 17/12/2026).
    "preferencial_ocupada": "a máquina preferencial estava ocupada",
    "preferencial_sem_sinal": "a máquina preferencial estava sem sinal",
    "preferencial_sessao_bloqueada": "a sessão do Windows da máquina preferencial estava bloqueada",
    "preferencial_com_job_perdido": "a máquina preferencial tinha um job perdido aguardando decisão",
    "preferencial_sem_a_versao": "a versão ainda não estava pronta na máquina preferencial",
    "preferencial_nao_apta": "a máquina preferencial não estava apta a executar (Agent desabilitado ou em manutenção, ou sem os dados)",
    "preferencial_indisponivel": "a máquina preferencial não pôde receber o job",
}
SEM_ASSINATURA = "versao_sem_assinatura"
ENTREGA_NAO_PASSOU = "entrega_nao_passou"

# A última conferência antes da oferta (scheduler) e a recusa do Agent, em texto. Sem texto próprio: vai o código.
_POR_QUE_NAO_FOI = {
    "AGENT_DISABLED": "o Agent está desabilitado",
    "AGENT_MAINTENANCE": "o Agent está em manutenção",
    "AGENT_UPDATING": "o Agent está atualizando",
    "AGENT_DRAINING": "o Agent não está recebendo execuções novas",
    "AGENT_OFFLINE": "o Agent está sem conexão",
    "AGENT_INSTANCE_MISSING": "o Agent ainda não abriu a sessão com o Portal",
    "RESOURCE_SNAPSHOT_EXPIRED": "a máquina não informou o estado dela há pouco",
    "INTERACTIVE_SESSION_UNAVAILABLE": "não há sessão do Windows aberta",
    "INTERACTIVE_SESSION_LOCKED": "a sessão do Windows está bloqueada",
    "INTERACTIVE_SESSION_EXPIRED": "a máquina não informou a sessão do Windows há pouco",
    "INSUFFICIENT_CPU_CAPACITY": "o processador está quase no limite",
    "RESOURCE_LOCKED": "a tela ou outro recurso da máquina está ocupado por outra execução",
    "RUNTIME_UNAVAILABLE": "falta o runtime da automação",
    "IMPLANTACAO_PENDENTE": "a versão ainda não terminou a implantação",
    "DADOS_BLOQUEADOS": "os dados da automação estão bloqueados",
    "DADOS_INDISPONIVEIS": "a máquina não tem os dados da automação",
    "AGENT_OVERLOADED": "a máquina está sem vaga",
}


def _em_texto(codigo: str, detalhes: dict[str, Any]) -> str:
    if codigo in ("INSUFFICIENT_MEMORY", "INSUFFICIENT_DISK") and detalhes.get("required_mb") is not None:
        o_que = "de memória livre" if codigo == "INSUFFICIENT_MEMORY" else "livres em disco"
        return (f"tem {detalhes.get('available_mb', 0)} MB {o_que} e a automação pede {detalhes['required_mb']} MB")
    return _POR_QUE_NAO_FOI.get(codigo, codigo)


def razao_da_entrega(falha: dict[str, Any] | None, nomes: dict[str, str]) -> str | None:
    """Por que a última entrega não deu certo: a máquina escolhida reprovou na conferência final ou o Agent recusou.
    ``None``: não houve entrega sem sucesso, ou a falha não diz de qual máquina."""
    falha = falha or {}
    maquina = nomes.get(falha.get("machine_id") or "")
    if falha.get("code") == "NO_ELIGIBLE_AGENT":
        razoes = [_em_texto(str(r.get("code")), r.get("details") or {}) for r in falha.get("reasons") or []]
    elif falha.get("code") == "AGENT_REJECTED":
        razoes = [f"o Agent recusou: {_em_texto(str(falha.get('rejection_code')), {})}"]
    else:
        return None
    if not maquina or not razoes:
        return None
    return f"{maquina}: {'; '.join(dict.fromkeys(razoes))}"


def motivo_da_entrega(falha: dict[str, Any] | None, nomes: dict[str, str]) -> dict[str, Any] | None:
    razao = razao_da_entrega(falha, nomes)
    if razao is None:
        return None
    return {"codigo": ENTREGA_NAO_PASSOU, "texto": f"{razao}. O Portal tenta de novo sozinho em até 5 minutos"}


def em_minutos(segundos: float) -> str:
    return f"{max(int(segundos // 60), 1)} min"


def motivo_do_prazo(tarefa: Any, prazo_s: int | None) -> dict[str, Any] | None:
    """Há quanto tempo o job espera com máquina livre e quando sai da fila (ADR-085). Só depois do primeiro minuto."""
    anotada = (tarefa.requirements_snapshot or {}).get(ESPERA_COM_MAQUINA_LIVRE) or {}
    esperou = float(anotada.get("acumulado_s") or 0.0)
    if not prazo_s or esperou < 60:
        return None
    return {"codigo": PRAZO_NA_FILA,
            "texto": f"há {em_minutos(esperou)} com máquina livre sem começar: sai da fila ao completar {em_minutos(prazo_s)}"}


def sem_assinatura(conferir: Callable[[int], str | None] | None, tarefa: Any) -> str | None:
    """Publicação assinada (27/11/2026): o código se o job não pode ir a um Agent porque a versão não
    tem assinatura válida. Automação externa (modo direto) não passa por isso."""
    if conferir is None or (tarefa.requirements_snapshot or {}).get("externa"):
        return None
    return conferir(int(tarefa.automation_version_id))
VALIDADE_TRAVA = timedelta(hours=24)


def maquinas_em_ordem(tarefa: Any) -> tuple[str, ...]:
    """As máquinas que a pessoa escolheu no Executar, na ordem de prioridade (17/12/2026)."""
    lista = (tarefa.requirements_snapshot or {}).get("maquinas_em_ordem") or ()
    return tuple(str(m) for m in lista if m)


def _maquina_do_dominio(m: Any, restantes: dict[str, tuple[float | None, str | None]]) -> Maquina:
    online = any(a["online"] and a["habilitado"] for a in m.agentes) or any(d["com_sinal"] for d in m.diretas)
    bloqueada = any(a["bloqueada"] for a in m.agentes if a["online"])
    rodando = tuple(EmExecucao(r["job_id"], r["pool"], *restantes.get(r["job_id"], (None, AGUARDANDO_SEM_PREVISAO)))
                    for r in m.rodando)
    return Maquina(m.id, online, {k: int(v) for k, v in m.capacidade.items()}, rodando, bloqueada, m.perdido)


def so_pelo_agent(maquinas: list[Any], automation_id: int | None, ids: frozenset[str]) -> frozenset[str]:
    """As de ``ids`` entre ``maquinas`` (as ativas) sem instância direta aprovada desta automação: só o Agent executaria."""
    diretas = {m.id for m in maquinas
               if any(d["automation_id"] == automation_id and d["status"] == "aprovada" for d in m.diretas)}
    return frozenset((ids & {m.id for m in maquinas}) - diretas)


def _compativeis(maquinas: list[Any], automation_id: int | None) -> frozenset[str]:
    """Máquinas com Agent habilitado, ou com instância direta aprovada desta automação.
    (Quarentena e revogada não recebem jobs.)"""
    return frozenset(
        m.id for m in maquinas
        if any(a["habilitado"] for a in m.agentes)
        or any(d["automation_id"] == automation_id and d["status"] == "aprovada" for d in m.diretas)
    )


def _tem_quem_execute(lida: Any, automation_id: int | None, tarefa: Any) -> bool:
    """A máquina tem quem execute o job agora: o Agent conectado ou o programa desta automação aberto (modo direto).
    Automação externa só roda no programa dela: com ele fechado, a máquina não está livre para ela."""
    requisitos = tarefa.requirements_snapshot or {}
    if any(d["automation_id"] == automation_id and d["status"] == "aprovada" and d["com_sinal"] for d in lida.diretas):
        return True
    if requisitos.get("externa") and not requisitos.get("local"):
        return False
    return any(a["online"] and a["habilitado"] and not a["bloqueada"] for a in lida.agentes)


def situacao_da_maquina(lida: Any | None, pool: str, automation_id: int | None) -> tuple[str, str]:
    """A situação de uma máquina para uma automação (Técnico › Como roda): ``disponivel``, ``ocupada``, ``offline``,
    ``manutencao`` ou ``indisponivel``, com o detalhe em texto. ``lida``: a máquina como o leitor da fila a lê
    (``None``: desativada ou apagada)."""
    if lida is None:
        return "indisponivel", "máquina desativada ou apagada"
    if any(a.get("manutencao") for a in lida.agentes):
        return "manutencao", "Agent em manutenção"
    maquina = _maquina_do_dominio(lida, {})
    diretas = [d for d in lida.diretas if d["automation_id"] == automation_id and d["status"] == "aprovada"]
    if not maquina.online and not any(d["com_sinal"] for d in diretas):
        return "offline", "sem sinal do Agent" if lida.agentes else "sem sinal da automação"
    if maquina.sessao_bloqueada:
        return "indisponivel", TEXTOS["sessao_bloqueada"]
    if maquina.job_perdido:
        return "indisponivel", TEXTOS["job_perdido_na_maquina"]
    if vagas_livres(maquina, pool) <= 0:
        rodando = len(maquina.rodando)
        return "ocupada", f"{rodando} execução(ões) em andamento" if rodando else "sem vaga para este modo"
    return "disponivel", "livre agora"


class MontarFila:
    """Estado da fila e das máquinas no formato das regras."""

    def __init__(self, reader: Any, estimar_job: Callable[..., Any], restante_rodando: Callable[..., Any],
                 nomes_etapas: Callable[[int], dict[str, str]] = lambda _versao: {}) -> None:
        self.reader = reader
        self.estimar_job = estimar_job            # (automation_version_id, itens, corte, job_id) -> EstimativaSoma
        self.restante_rodando = restante_rodando  # (execution_id, job_id, desde, agora) -> (segundos|None, motivo|None)
        self.nomes_etapas = nomes_etapas          # automation_version_id -> {chave da etapa: nome}

    def _sem_os_dados(self, automation_id: int | None, version_id: int) -> frozenset[str]:
        """As máquinas que os dados da automação tiram da vez (bloqueadas, antiga principal e cópia; ADR-071)."""
        ler = getattr(self.reader, "maquinas_sem_os_dados", None)
        return ler(automation_id, version_id) if ler is not None else frozenset()

    def _sem_a_versao(self, version_id: int, cache: dict[int, frozenset[str]]) -> frozenset[str]:
        """As máquinas em que o Agent recusaria a versão, porque a implantação dela não terminou lá (21/12/2026)."""
        if version_id not in cache:
            ler = getattr(self.reader, "maquinas_sem_a_versao", None)
            cache[version_id] = ler(version_id) if ler is not None else frozenset()
        return cache[version_id]

    def _politica(self, automation_id: int | None,
                  cache: dict[Any, tuple[tuple[str, ...] | None, str]]) -> tuple[tuple[str, ...] | None, str]:
        """As máquinas da automação em ordem e o modo (17/12/2026). ``None``: a automação não tem lista (qualquer
        máquina que sirva); ``()``: tem lista, mas nenhuma habilitada (o job espera). Sem a leitura (testes antigos):
        sem lista."""
        if automation_id not in cache:
            ler = getattr(self.reader, "politica_de_despacho", None)
            cache[automation_id] = ler(automation_id) if ler is not None else (None, "proxima")
        return cache[automation_id]

    def execute(self, agora: datetime) -> tuple[list[JobNaFila], list[Maquina], dict[str, Any], list[Any]]:
        lidas = self.reader.maquinas(agora)
        politicas: dict[Any, tuple[tuple[str, ...] | None, str]] = {}
        versoes: dict[int, frozenset[str]] = {}
        restantes = {r["job_id"]: self.restante_rodando(r["execution_id"], r["job_id"], r["desde"], agora)
                     for m in lidas for r in m.rodando}
        maquinas = [_maquina_do_dominio(m, restantes) for m in lidas]
        jobs: list[JobNaFila] = []
        detalhes: dict[str, Any] = {}
        for linha in self.reader.jobs_na_fila():
            tarefa = linha["tarefa"]
            automation_id = self.reader.automation_id(tarefa.automation_version_id)
            soma = self.estimar_job(tarefa.automation_version_id, linha["itens"], agora, tarefa.id)
            motivos = tuple(dict.fromkeys(
                p.motivo for p in getattr(soma, "partes", ()) if getattr(p, "motivo", None))) if not soma.completa else ()
            # A ordem do pedido (o Executar) vale sobre a da automação; o modo é sempre o da automação.
            da_automacao, modo = self._politica(automation_id, politicas)
            pedidas = maquinas_em_ordem(tarefa)
            enfileirado = tarefa.enqueued_at or tarefa.created_at
            base = int(tarefa.priority or 0)
            sem_no_agent = self._sem_a_versao(tarefa.automation_version_id, versoes)
            sem_os_dados = self._sem_os_dados(automation_id, tarefa.automation_version_id)
            sem_a_versao = so_pelo_agent(lidas, automation_id, sem_no_agent)
            jobs.append(JobNaFila(
                id=tarefa.id, pool=tarefa.pool or "background", prioridade=prioridade_efetiva(base, enfileirado, agora),
                lote=tarefa.enqueue_batch_id or tarefa.execution_id, enfileirado_em=enfileirado,
                estimativa_s=soma.segundos if soma.completa else None,
                maquinas_compativeis=_compativeis(lidas, automation_id) - sem_os_dados - sem_a_versao,
                sem_a_versao=sem_a_versao,
                posicao_manual=tarefa.manual_position,
                maquina_obrigatoria=tarefa.required_machine_id, motivos_estimativa=motivos,
                maquinas_em_ordem=pedidas or da_automacao or (), restrita=bool(pedidas) or da_automacao is not None,
                aguardar_preferida=modo == "aguardar", prioridade_base=base))
            detalhes[tarefa.id] = {"tarefa": tarefa, "itens": linha["itens"], "automation_id": automation_id,
                                   "estimativa": soma, "sem_no_agent": sem_no_agent, "sem_os_dados": sem_os_dados}
        return jobs, maquinas, detalhes, lidas


def _lista(valores: list[str], limite: int = 3) -> str:
    return ", ".join(valores[:limite]) + (f" e mais {len(valores) - limite}" if len(valores) > limite else "")


def _partes_sem_base(soma: Any, codigo: str) -> list[Any]:
    return [p for p in getattr(soma, "partes", ()) if getattr(p, "motivo", None) == codigo]


class VerFila:
    """A fila como o operador lê: cada motivo diz de quem é (etapa, item ou o job que segura a vaga).

    Motivo que cita outro job leva ``automation_id`` para a API trocar o texto por um genérico
    quando o usuário não pode ver aquela automação.
    """

    def __init__(self, montar: MontarFila, conferir_publicacao: Callable[[int], str | None] | None = None,
                 prazo_na_fila: Callable[[], int] | None = None) -> None:
        self.montar = montar
        self.conferir_publicacao = conferir_publicacao
        self.prazo_na_fila = prazo_na_fila

    def _etapas_sem_base(self, d: dict[str, Any]) -> list[str]:
        nomes = self.montar.nomes_etapas(d["tarefa"].automation_version_id)
        partes = [p for p in getattr(d["estimativa"], "partes", ()) if getattr(p, "segundos", 0) is None]
        return list(dict.fromkeys(nomes.get(p.etapa, p.etapa) for p in partes))

    def _motivo(self, codigo: str, d: dict[str, Any], aguardando: str | None,
                detalhes: dict[str, Any]) -> dict[str, Any]:
        motivo: dict[str, Any] = {"codigo": codigo, "texto": TEXTOS.get(codigo, codigo)}
        if codigo in ("sem_historico_etapa", "configuracao_mudou"):
            partes = _partes_sem_base(d["estimativa"], codigo)
            nomes = self.montar.nomes_etapas(d["tarefa"].automation_version_id)
            etapas = list(dict.fromkeys(nomes.get(p.etapa, p.etapa) for p in partes if p.etapa in nomes))
            itens = sorted({p.item for p in partes if p.item})
            if codigo == "sem_historico_etapa" and not nomes:
                motivo["texto"] = "a automação não declara etapas no manifesto, então não há base para estimar"
            elif codigo == "sem_historico_etapa" and etapas:
                sujeito = f"etapa {etapas[0]}" if len(etapas) == 1 else f"etapas {_lista(etapas)}"
                alvo = f" (item {itens[0]})" if len(itens) == 1 else (f" (itens {_lista(itens)})" if itens else "")
                motivo["texto"] = f"{sujeito}{alvo} rodando pela primeira vez, sem histórico de estimativas"
            elif codigo == "configuracao_mudou" and itens:
                motivo["texto"] = (f"a configuração que muda o trabalho mudou para {'o item' if len(itens) == 1 else 'os itens'} "
                                   f"{_lista(itens)}: o histórico anterior não serve de base")
        elif codigo in (AGUARDANDO_SEM_PREVISAO, ACIMA_DA_ESTIMATIVA) and aguardando:
            if aguardando in detalhes:
                outro = detalhes[aguardando]
                automation_id, itens = outro["automation_id"], [i["chave"] for i in outro["itens"]]
            else:
                automation_id, itens = self.montar.reader.descrever_job(aguardando)
            nome = self.montar.reader.automation_name(automation_id) or "outro job"
            quem = f"{nome} ({_lista(itens)})" if itens else nome
            motivo["texto"] = (f"aguardando o término de {quem}, que está sem previsão" if codigo == AGUARDANDO_SEM_PREVISAO
                               else f"aguardando {quem}, que já passou da estimativa")
            motivo["automation_id"] = automation_id
        return motivo

    def agendados(self, agora: datetime, pedidos: list[dict[str, Any]]) -> dict[str, Any]:
        """A Agenda (28/12/2026): quando cada execução agendada deve começar e terminar, depois do que está rodando e
        na fila, nas mesmas máquinas que o despacho usaria. ``pedidos``: ``{id, automation_id, version_id, pool,
        estimativa_s, quando}``. Devolve ``{id: Previsao}``."""
        jobs, maquinas, _detalhes, lidas = self.montar.execute(agora)
        politicas: dict[Any, tuple[tuple[str, ...] | None, str]] = {}
        versoes: dict[int, frozenset[str]] = {}
        agendados = []
        for p in pedidos:
            automation_id, version_id = p["automation_id"], p["version_id"]
            da_automacao, modo = self.montar._politica(automation_id, politicas)
            fora = self.montar._sem_os_dados(automation_id, version_id) if version_id else frozenset()
            if version_id:
                fora = fora | so_pelo_agent(lidas, automation_id, self.montar._sem_a_versao(version_id, versoes))
            agendados.append((JobNaFila(
                id=p["id"], pool=p["pool"], prioridade=0, lote=p["id"], enfileirado_em=p["quando"],
                estimativa_s=p["estimativa_s"], maquinas_compativeis=_compativeis(lidas, automation_id) - fora,
                maquinas_em_ordem=da_automacao or (), restrita=da_automacao is not None,
                aguardar_preferida=modo == "aguardar"), p["quando"]))
        nomes = {m.id: m.nome for m in lidas}
        return {chave: replace(p, maquina_id=nomes.get(p.maquina_id, p.maquina_id) if p.maquina_id else None)
                for chave, p in prever_agendados(jobs, maquinas, agora, agendados).items()}

    def execute(self, agora: datetime) -> dict[str, Any]:
        jobs, maquinas, detalhes, lidas = self.montar.execute(agora)
        nomes = {m.id: m.nome for m in lidas}
        previsoes = prever(jobs, maquinas, agora)
        por_job = {job.id: job for job in jobs}
        prazo_s = self.prazo_na_fila() if self.prazo_na_fila is not None and jobs else None
        linhas = []
        for previsao in previsoes:
            d = detalhes[previsao.job_id]
            job = por_job[previsao.job_id]
            tarefa, soma = d["tarefa"], d["estimativa"]
            # A última entrega não passou: dizer que começa agora seria inventar horário.
            entrega = motivo_da_entrega(tarefa.last_scheduling_failure, nomes) if previsao.inicio is not None else None
            if entrega is not None:
                previsao = replace(previsao, inicio=None, fim=None)
            prazo = motivo_do_prazo(tarefa, prazo_s)
            linhas.append({
                "posicao": previsao.posicao,
                "job_id": tarefa.id,
                "execution_id": tarefa.execution_id,
                "automation_id": d["automation_id"],
                "automacao": self.montar.reader.automation_name(d["automation_id"]),
                "pool": tarefa.pool,
                "itens": [i["chave"] for i in d["itens"]],
                "prioridade": tarefa.priority,
                "prioridade_efetiva": job.prioridade,  # com o envelhecimento (um nível a cada 30 min, até Alta)
                "posicao_manual": tarefa.manual_position,
                "maquina_prevista": previsao.maquina_id,
                "maquina_prevista_nome": nomes.get(previsao.maquina_id),
                "maquina_obrigatoria": tarefa.required_machine_id,
                # A ordem que vale para o job: a do pedido (Executar) ou a da automação (Técnico › Como roda).
                "maquinas_em_ordem": [{"id": m, "nome": nomes.get(m)} for m in job.maquinas_em_ordem],
                "ordem_do_pedido": bool(maquinas_em_ordem(tarefa)),
                "aguardar_preferida": job.aguardar_preferida and bool(job.maquinas_em_ordem),
                "inicio_previsto": previsao.inicio.isoformat() if previsao.inicio else None,
                "termino_previsto": previsao.fim.isoformat() if previsao.fim else None,
                "estimativa_s": soma.segundos if soma.completa else None,
                "estimativa_minima_s": soma.segundos if not soma.completa else None,
                "etapas_sem_base": self._etapas_sem_base(d),
                "motivos": [*self._sem_assinatura(tarefa), *(m for m in (entrega, prazo) if m is not None),
                            *(self._motivo(c, d, previsao.aguardando, detalhes) for c in previsao.motivos)],
                "enfileirado_em": (tarefa.enqueued_at or tarefa.created_at).isoformat(),
            })
        perdidos = []
        for p in self.montar.reader.jobs_perdidos():
            tarefa = p["tarefa"]
            automation_id = self.montar.reader.automation_id(tarefa.automation_version_id)
            perdidos.append({
                "job_id": tarefa.id, "execution_id": tarefa.execution_id, "automation_id": automation_id,
                "automacao": self.montar.reader.automation_name(automation_id),
                "itens": list((tarefa.input or {}).get("itens") or []), "maquina_id": p["maquina_id"],
                "maquina_nome": p["maquina_nome"], "perdido_em": tarefa.lost_at.isoformat() if tarefa.lost_at else None,
                "motivo": tarefa.failure_summary,
                "estado_central": bool((tarefa.retry_policy or {}).get("central_state", False)),
            })
        return {
            "gerado_em": agora.isoformat(),
            "jobs": linhas,
            "perdidos": perdidos,
            "maquinas": [{
                "id": m.id, "nome": nomes.get(m.id), "online": m.online, "sessao_bloqueada": m.sessao_bloqueada,
                "job_perdido": m.job_perdido, "capacidade": m.capacidade,
                "rodando": [{"job_id": r.job_id, "pool": r.pool, "restante_s": r.restante_s,
                             "motivo": TEXTOS.get(r.motivo or "", r.motivo)} for r in m.rodando],
                "vagas_tela": vagas_livres(m, TELA),
            } for m in maquinas],
        }

    def _sem_assinatura(self, tarefa: Any) -> list[dict[str, Any]]:
        codigo = sem_assinatura(self.conferir_publicacao, tarefa)
        if codigo is None:
            return []
        return [{"codigo": SEM_ASSINATURA, "texto": f"{TEXTOS[SEM_ASSINATURA]} ({codigo})", "publicacao": codigo}]


def rastro_do_despacho(job: JobNaFila, usada: str, maquinas: dict[str, Maquina], tarefa: Any,
                       agora: datetime, nomes: dict[str, str] | None = None) -> dict[str, Any]:
    """O que fica no job para o histórico (17/12/2026): a preferencial, a usada, o motivo do desvio, a prioridade
    pedida e a aplicada (com o envelhecimento) e quanto esperou na fila. A última entrega vale. Os nomes das
    máquinas e o texto do motivo ficam junto: o histórico não depende de a máquina ainda existir."""
    nomes = nomes or {}
    enfileirado = tarefa.enqueued_at or tarefa.created_at
    espera = (agora - (enfileirado if enfileirado.tzinfo else enfileirado.replace(tzinfo=agora.tzinfo))).total_seconds() \
        if enfileirado else None
    escolhida = preferencial(job)
    motivo = motivo_do_desvio(job, usada, maquinas)
    return {"preferencial": escolhida, "preferencial_nome": nomes.get(escolhida) if escolhida else None,
            "usada": usada, "usada_nome": nomes.get(usada, usada),
            "motivo": motivo, "motivo_texto": TEXTOS.get(motivo) if motivo else None,
            "ordem": list(job.maquinas_em_ordem), "ordem_nomes": [nomes.get(m, m) for m in job.maquinas_em_ordem],
            "modo": "aguardar" if job.aguardar_preferida else "proxima",
            "prioridade_pedida": job.prioridade_base if job.prioridade_base is not None else job.prioridade,
            "prioridade_aplicada": job.prioridade,
            "espera_s": int(max(espera, 0)) if espera is not None else None, "em": agora.isoformat()}


class DespacharFila:
    """Cada máquina com vaga pega o primeiro job compatível, na mesma ordem da previsão.

    Agent: o job fica ``ready`` só para aquele Agent (oferta e commit continuam no fluxo
    existente) e leva a trava de tela da máquina. Modo direto: a trava de tela é tomada
    aqui (o índice único garante uma por máquina) e a tentativa direta é criada.
    """

    def __init__(self, montar: MontarFila, reader: Any, tasks: Any, iniciar_direta: Callable[..., Any],
                 transaction: Any, limite_simultaneas: Callable[[], int] | None = None,
                 conferir_publicacao: Callable[[int], str | None] | None = None,
                 prazo_na_fila: Callable[[], int] | None = None, prazos: Any = None) -> None:
        self.montar = montar
        # Prazo na fila com máquina livre, em segundos (0: sem limite), e quem grava a espera e encerra o job.
        self.prazo_na_fila = prazo_na_fila
        self.prazos = prazos
        self.encerrados: list[str] = []  # os jobs que a última rodada tirou da fila pelo prazo
        # Publicação assinada: versão sem assinatura válida não é entregue a um Agent (fica na fila com o motivo).
        self.conferir_publicacao = conferir_publicacao
        self.reader = reader
        self.tasks = tasks
        self.iniciar_direta = iniciar_direta
        self.transaction = transaction
        # Limite do sistema "execuções ao mesmo tempo": acima dele, os jobs esperam na fila.
        self.limite_simultaneas = limite_simultaneas

    def execute(self, agora: datetime) -> list[dict[str, Any]]:
        # Reserva atômica: um despacho por vez (a trava solta no commit do fim). Sem ela, duas rodadas juntas
        # poderiam ver a mesma vaga livre e entregar dois jobs à mesma máquina.
        travar = getattr(self.reader, "travar_despacho", None)
        if travar is not None:
            travar()
        # Oferta recusada não é falha: o job volta para a fila e é planejado de novo.
        for parado in self.reader.ready_sem_tentativa():
            tarefa = self.tasks.get(parado.id)
            self.tasks.save(replace(tarefa, status="queued", requirements_snapshot=requisitos_sem_destino(tarefa.requirements_snapshot),
                                    last_scheduling_failure=None))
        jobs, maquinas, detalhes, lidas = self.montar.execute(agora)
        lidas_por_id = {m.id: m for m in lidas}
        # Job que voltou do Agent (recusa, oferta vencida) espera antes de ser entregue de novo.
        restantes = [job for job in jobs if pronto_para_entregar(detalhes[job.id]["tarefa"].available_at, agora)]
        entregues: list[dict[str, Any]] = []
        vagas = None if self.limite_simultaneas is None else self.limite_simultaneas() - self.reader.em_andamento()
        # O estado de cada máquina neste despacho: quem pega um job deixa de estar livre para os seguintes
        # (as máquinas em ordem de prioridade de um job dependem de quais estão livres agora).
        estado = {m.id: m for m in maquinas}

        def livres(pool: str) -> set[str]:
            return {i for i, m in estado.items() if disponivel(m) and vagas_livres(m, pool) > 0}

        originais = {job.id: job for job in restantes}  # o rastro usa a lista do pedido, sem os cortes abaixo
        nomes = {m.id: m.nome for m in lidas}
        # Várias passadas: a máquina preferencial pode vir depois (pelo id) de uma alternativa que pulou o job
        # esperando por ela; cada passada vê quem ficou ocupado na anterior. Para quando nada mais sai.
        andou = True
        while andou and restantes and (vagas is None or len(entregues) < vagas):
            andou = False
            for maquina_id in sorted(estado):
                for pool in sorted(estado[maquina_id].capacidade):
                    while restantes and (vagas is None or len(entregues) < vagas):
                        maquina = estado[maquina_id]
                        job = proximo_job(maquina, pool, restantes, livres(pool))
                        if job is None:
                            break
                        restantes.remove(job)
                        rastro = rastro_do_despacho(originais[job.id], maquina.id, estado, detalhes[job.id]["tarefa"],
                                                    agora, nomes)
                        destino = self._entregar(job, maquina, lidas_por_id[maquina.id], detalhes[job.id], agora, rastro)
                        andou = True
                        if destino is None:
                            # Não deu para entregar nesta máquina (ex.: a automação direta dela sem sinal): nesta
                            # rodada o job segue para a próxima da lista, sem ela (no modo "aguardar", espera).
                            if not job.maquina_obrigatoria and not (job.aguardar_preferida and job.maquinas_em_ordem):
                                restantes.append(replace(
                                    job, maquinas_em_ordem=tuple(m for m in job.maquinas_em_ordem if m != maquina.id),
                                    maquinas_compativeis=job.maquinas_compativeis - {maquina.id},
                                    restrita=job.restrita or bool(job.maquinas_em_ordem)))
                            continue
                        entregues.append(destino)
                        estado[maquina_id] = replace(maquina, rodando=(*maquina.rodando, EmExecucao(job.id, job.pool, None)))
        # Com o limite de execuções ao mesmo tempo atingido, o job espera a vez: o prazo não conta.
        saiu = {e["job_id"] for e in entregues}
        self._conferir_prazos([j for j in jobs if j.id not in saiu], estado, lidas_por_id, detalhes, nomes, agora,
                              tem_vaga=vagas is None or len(entregues) < vagas)
        self.transaction.commit()
        return entregues

    def _conferir_prazos(self, esperando: list[JobNaFila], estado: dict[str, Maquina], lidas: dict[str, Any],
                         detalhes: dict[str, Any], nomes: dict[str, str], agora: datetime, *, tem_vaga: bool) -> None:
        """Quem ficou na fila com uma máquina livre para ele soma a espera; passou do prazo, sai da fila (ADR-085)."""
        self.encerrados = []
        prazo_s = self.prazo_na_fila() if self.prazo_na_fila is not None and self.prazos is not None else 0
        if not prazo_s:
            return
        for job in esperando:
            d = detalhes[job.id]
            livre = tem_vaga and any(
                m in estado and disponivel(estado[m]) and vagas_livres(estado[m], job.pool) > 0
                and _tem_quem_execute(lidas[m], d["automation_id"], d["tarefa"])
                for m in destinos_do_prazo(job, d["sem_os_dados"]))
            anotada = (d["tarefa"].requirements_snapshot or {}).get(ESPERA_COM_MAQUINA_LIVRE)
            esperou, gravar = contar_espera(anotada, livre, agora)
            if livre and esperou >= prazo_s:
                resumo = f"{NAO_COMECOU_A_TEMPO}: ficou {em_minutos(esperou)} na fila com máquina livre."
                if self.prazos.encerrar(job_id=job.id, resumo=resumo, motivo=self._por_que_nao_saiu(job, d, nomes), now=agora):
                    self.encerrados.append(job.id)
            elif gravar is not None:
                self.prazos.anotar(job_id=job.id, espera=gravar)

    def _por_que_nao_saiu(self, job: JobNaFila, detalhe: dict[str, Any], nomes: dict[str, str]) -> str:
        tarefa = detalhe["tarefa"]
        codigo = sem_assinatura(self.conferir_publicacao, tarefa)
        if codigo is not None:
            return f"{TEXTOS[SEM_ASSINATURA]} ({codigo})"
        if not alvos(job):
            return TEXTOS[VERSAO_NAO_PRONTA]
        return razao_da_entrega(tarefa.last_scheduling_failure, nomes) or "nenhuma máquina livre recebeu a execução"

    def _entregar(self, job: JobNaFila, maquina: Maquina, lida: Any, detalhe: dict[str, Any], agora: datetime,
                  rastro: dict[str, Any] | None = None):
        tarefa = self.tasks.get(job.id)
        # Automação externa roda só na instância direta dela: um Agent na máquina não a recebe.
        # Pasta local (Fase 5b): sem pacote; vai ao Agent da máquina, que só aceita com a confirmação da janela.
        local = bool((tarefa.requirements_snapshot or {}).get("local"))
        pasta_assinada = bool((tarefa.requirements_snapshot or {}).get("pasta_assinada"))
        externa = bool((tarefa.requirements_snapshot or {}).get("externa")) and not local
        # Pasta assinada (Fase 5c): a assinatura vale como a de um pacote (cadeia inteira); pasta sem assinatura, pela janela.
        assinada = externa or (local and not pasta_assinada) or sem_assinatura(self.conferir_publicacao, tarefa) is None
        # Máquina com a instância direta e sem a versão no Agent: vai pela direta.
        sem_no_agent = maquina.id in (detalhe.get("sem_no_agent") or ())
        agente = None if externa or not assinada or sem_no_agent else next(
            (a for a in lida.agentes if a["online"] and a["habilitado"] and not a["bloqueada"]), None)
        if agente is not None:
            requisitos = dict(tarefa.requirements_snapshot or {})
            requisitos["dispatch"] = {**(requisitos.get("dispatch") or {}), "required_agent_id": agente["id"],
                                      "machine_id": maquina.id}
            if rastro is not None:
                requisitos["rastro_do_despacho"] = rastro
            if job.pool == TELA:
                travas = [r for r in requisitos.get("exclusive_resources") or []
                          if not (isinstance(r, dict) and r.get("scope") == "maquina_tela")]
                requisitos["exclusive_resources"] = [*travas, {"key": f"machine:{maquina.id}:screen", "scope": "maquina_tela"}]
            self.tasks.save(replace(tarefa, status="ready", ready_at=agora, requirements_snapshot=requisitos,
                                    available_at=None, next_scheduling_attempt_at=None))
            return {"job_id": job.id, "maquina_id": maquina.id, "modo": "agente", "executor": agente["id"]}
        direta = next((d for d in lida.diretas if d["automation_id"] == detalhe["automation_id"]
                       and d["status"] == "aprovada" and d["com_sinal"]), None)
        if direta is None:
            return None
        tentativa_id = f"att_{uuid4().hex}"
        ponto = self.reader.savepoint()  # tentativa e trava juntas: sem trava, nada fica gravado
        self.iniciar_direta(task_execution_id=job.id, attempt_id=tentativa_id, direct_instance_id=direta["id"],
                            machine_id=maquina.id, now=agora)
        if job.pool == TELA and not self.reader.tentar_trava_de_tela(
                lock_id=f"lock_{uuid4().hex}", machine_id=maquina.id, attempt_id=tentativa_id, agora=agora,
                validade=VALIDADE_TRAVA):
            ponto.rollback()
            return None
        ponto.commit()
        if rastro is not None:
            atual = self.tasks.get(job.id)
            self.tasks.save(replace(atual, requirements_snapshot={**(atual.requirements_snapshot or {}),
                                                                  "rastro_do_despacho": rastro}))
        return {"job_id": job.id, "maquina_id": maquina.id, "modo": "direto", "executor": direta["id"]}
