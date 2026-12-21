"""A fila para quem não tem "Detalhes técnicos" (ADR-082).

A ordem, as previsões e os motivos são os mesmos da fila de sempre (``VerFila``); muda só o que vai ao
navegador:

- nenhuma máquina, ordem de máquinas, pool, prioridade técnica nem rastro do despacho;
- o motivo da espera em linguagem de quem usa a automação ("aguardando a vez"), sem citar máquina;
- a execução de uma automação que a pessoa não vê sai **anonimizada** ("Outra automação"), só com a
  posição, a situação e as previsões. Nada de nome, pessoa, item, categoria, parâmetro, id ou link.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from typing import Any

from modules.dispatch.domain.fila import (
    ACIMA_DA_ESTIMATIVA,
    AGUARDANDO_SEM_PREVISAO,
    JOB_PERDIDO_NA_MAQUINA,
    MAQUINA_OCUPADA,
    MAQUINA_SEM_SINAL,
    NENHUMA_HABILITADA,
    PRAZO_NA_FILA,
    SEM_HISTORICO,
    SEM_MAQUINA_COMPATIVEL,
    SESSAO_BLOQUEADA,
    VERSAO_NAO_PRONTA,
)

AGUARDANDO_A_VEZ = "aguardando a vez"
AMBIENTE = "aguardando o ambiente de execução ficar disponível"
NAO_PRONTA = "a automação ainda não está pronta para executar: avise o responsável por ela"

_MOTIVOS = {
    SEM_HISTORICO: "primeira execução desta etapa: ainda não há base para prever o tempo",
    "configuracao_mudou": "o cadastro do item mudou: a previsão de tempo será refeita",
    AGUARDANDO_SEM_PREVISAO: "aguardando outra execução que não tem previsão de término",
    ACIMA_DA_ESTIMATIVA: "a execução anterior está levando mais tempo que o previsto",
    MAQUINA_SEM_SINAL: AMBIENTE,
    SESSAO_BLOQUEADA: AMBIENTE,
    JOB_PERDIDO_NA_MAQUINA: AMBIENTE,
    MAQUINA_OCUPADA: AGUARDANDO_A_VEZ,
    SEM_MAQUINA_COMPATIVEL: NAO_PRONTA,
    NENHUMA_HABILITADA: NAO_PRONTA,
    VERSAO_NAO_PRONTA: NAO_PRONTA,
    "versao_sem_assinatura": NAO_PRONTA,
    "entrega_nao_passou": AMBIENTE,
    PRAZO_NA_FILA: AMBIENTE,
}


def motivo_simples(codigo: str | None) -> str:
    """O motivo da espera sem infraestrutura. Código desconhecido vira "aguardando a vez"."""
    if codigo and codigo.startswith("preferencial_"):
        return AMBIENTE
    return _MOTIVOS.get(codigo or "", AGUARDANDO_A_VEZ)


def motivos_simples(motivos: Iterable[dict[str, Any]]) -> list[dict[str, str]]:
    """Sem repetir a mesma frase (dois códigos de máquina viram um "aguardando o ambiente")."""
    textos = dict.fromkeys(motivo_simples(m.get("codigo")) for m in motivos)
    return [{"texto": t} for t in textos]


def job_simples(job: dict[str, Any]) -> dict[str, Any]:
    """Um job que a pessoa vê, sem máquina, pool, ordem de máquinas e detalhes da estimativa."""
    return {
        "posicao": job["posicao"], "job_id": job["job_id"], "execution_id": job["execution_id"],
        "automation_id": job["automation_id"], "automacao": job["automacao"], "itens": job["itens"],
        "prioridade": job["prioridade"], "prioridade_efetiva": job["prioridade_efetiva"],
        "inicio_previsto": job["inicio_previsto"], "termino_previsto": job["termino_previsto"],
        "estimativa_s": job.get("estimativa_s"), "enfileirado_em": job["enfileirado_em"],
        "motivos": motivos_simples(job["motivos"]),
    }


def job_anonimo(job: dict[str, Any]) -> dict[str, Any]:
    """Execução de automação que a pessoa não vê: só o lugar na fila e as previsões."""
    return {"posicao": job["posicao"], "anonima": True, "situacao": "aguardando",
            "inicio_previsto": job["inicio_previsto"], "termino_previsto": job["termino_previsto"]}


def perdido_simples(perdido: dict[str, Any]) -> dict[str, Any]:
    """Execução interrompida que espera a decisão de continuar ou recomeçar, sem a máquina."""
    return {k: perdido[k] for k in ("job_id", "execution_id", "automation_id", "automacao", "itens", "perdido_em",
                                    "estado_central") if k in perdido}


def em_execucao(rodando: Iterable[dict[str, Any]], pode_ver: Callable[[int | None], bool],
                termino: Callable[[dict[str, Any]], str | None], tecnica: bool) -> list[dict[str, Any]]:
    """O que está rodando agora, para a fila mostrar junto do que espera. Execução que a pessoa não vê
    sai anonimizada (só a situação e o término previsto)."""
    saida: list[dict[str, Any]] = []
    vistas: set[str] = set()
    for r in rodando:
        if r["execucao_id"] in vistas:
            continue
        vistas.add(r["execucao_id"])
        previsto = termino(r)
        if not pode_ver(r["automation_id"]):
            saida.append({"anonima": True, "situacao": "rodando", "termino_previsto": previsto})
            continue
        linha = {"execucao_id": r["execucao_id"], "job_id": r["job_id"], "automation_id": r["automation_id"],
                 "automacao": r["automacao"], "itens": [i["chave"] if isinstance(i, dict) else i for i in r["itens"]],
                 "situacao": "rodando", "desde": r["desde"].isoformat() if r.get("desde") else None,
                 "termino_previsto": previsto}
        if tecnica:
            linha.update({"maquina_id": r["maquina_id"], "maquina": r["maquina_nome"]})
        saida.append(linha)
    return saida
