"""Avisos entre processos que aceleram o trabalho, sem ser a fonte da verdade (ADR-089).

O aviso vai pelo ``NOTIFY`` do PostgreSQL. Dado na mesma transação de quem grava, ele só sai no commit: quem acorda já
encontra o dado. Se um aviso se perder, quem escuta relê sozinho no ritmo de antes (o despacho a cada 5 s, a entrega de
comandos a cada 2 s).
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text

# Comando novo para um Agent (a chave é o agent_id): a conexão dele entrega na hora.
CANAL_COMANDOS = "portal_comandos"
# Algo mudou o que a fila pode entregar (job novo, máquina livre, Agent conectado): o despacho roda na hora.
CANAL_DESPACHO = "portal_despacho"
# Uma automação começou a esperar uma pessoa (ADR-094): as notificações saem na hora, sem a volta de 30 s.
CANAL_NOTIFICACOES = "portal_notificacoes"


def avisar_no_commit(db: Any, canal: str, chave: str = "") -> None:
    """Avisa quando a transação de ``db`` fizer commit (nada sai se ela voltar atrás). Fora do PostgreSQL, nada."""
    bind = db.get_bind() if hasattr(db, "get_bind") else None
    if bind is None or bind.dialect.name != "postgresql":
        return
    db.execute(text("SELECT pg_notify(:canal, :chave)"), {"canal": canal, "chave": chave[:200]})
