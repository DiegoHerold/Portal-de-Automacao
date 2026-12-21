"""Execuções para quem não tem "Detalhes técnicos" (ADR-082).

Os mesmos dados do Histórico e do Acompanhar, sem máquina, versão, tentativa técnica, rastro do despacho e
mensagem de erro interna. A falha vira uma frase do que aconteceu e do que a pessoa pode fazer.
"""

from __future__ import annotations

from typing import Any

from modules.dispatch.domain.fila import NAO_COMECOU_A_TEMPO

# O que sai da resposta em qualquer nível (Histórico, Acompanhar, Painel). O ``modo`` (agente ou direto) fica:
# é ele que diz se o Parar oferece "depois do item atual".
CHAVES_TECNICAS = frozenset({
    "maquina", "maquina_id", "maquina_nome", "maquinas", "pool", "despacho", "versao", "versao_id",
    "automation_version_id", "versao_publicada", "worker_id", "agent_id", "agent_instance_id", "tentativa_id",
    "executor_type", "maquina_prevista", "maquina_prevista_nome", "maquina_obrigatoria", "maquinas_em_ordem",
    "ordem_do_pedido", "aguardar_preferida", "sinal_da_instancia", "rastro", "repositorio", "referencia",
    "commit", "sha256", "caminho", "objeto", "storage_key", "processos",
})

_FALHAS = {
    "failed": ("A automação não conseguiu terminar.",
               "Veja os itens com problema. Use Continuar para tentar de novo só o que faltou; se o erro se repetir, "
               "avise o responsável pela automação."),
    "partially_succeeded": ("A automação terminou, mas alguns itens ficaram com problema.",
                            "Veja os itens com problema e use Continuar para tentar de novo só eles."),
    "timed_out": ("A execução passou do tempo limite de execução.",
                  "Use Continuar para seguir do ponto em que parou. Se acontecer de novo, avise o responsável."),
    "lost": ("A execução foi interrompida antes de terminar.",
             "Use Continuar para seguir do ponto em que parou."),
    "cancelled": ("A execução foi cancelada.", None),
}


def falha_para_pessoa(status: str | None, falha: str | None) -> dict[str, str | None] | None:
    """``{o_que_aconteceu, o_que_fazer}`` de uma execução que não deu certo; ``None`` quando deu."""
    if (falha or "").startswith(NAO_COMECOU_A_TEMPO) and status in ("cancelled", None):
        return {"o_que_aconteceu": "A execução ficou tempo demais na fila e não começou.",
                "o_que_fazer": "Use Continuar para pôr na fila de novo. Se acontecer outra vez, avise o responsável "
                               "pela automação."}
    if status not in _FALHAS:
        return {"o_que_aconteceu": "A execução não terminou como esperado.", "o_que_fazer": None} if falha else None
    o_que, fazer = _FALHAS[status]
    return {"o_que_aconteceu": o_que, "o_que_fazer": fazer}


def linha_simples(linha: dict[str, Any]) -> dict[str, Any]:
    """Uma linha do Histórico sem as chaves técnicas e com a falha explicada."""
    saida = {k: v for k, v in linha.items() if k not in CHAVES_TECNICAS and k != "falha"}
    saida["falha"] = (falha_para_pessoa(linha.get("status"), linha.get("falha")) or {}).get("o_que_aconteceu")
    return saida
