"""Quem usa cada versão do Python das máquinas (Agent 0.5.0, ADR-068), só leitura.

A fonte é o que o Fleet já grava: ``preparos_de_automacao`` (o Python que cada máquina prepara para cada versão de
automação, tirado do ``.python-version`` do pacote assinado) e ``implantacoes_de_maquina`` (como a implantação terminou
lá). Uma implantação ``disponivel`` é a validação de verdade do runtime: na máquina, o ambiente foi criado, as
dependências instaladas e os testes de prontidão passaram com ele.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

_USOS = text(
    """
    SELECT p.python, p.machine_id, m.name AS maquina, a.id AS automation_id, a.name AS automacao, av.version AS versao,
           i.situacao, i.atualizada_em, i.relatorio ->> 'error_code' AS codigo
      FROM preparos_de_automacao p
      JOIN automation_versions av ON av.id = p.automation_version_id
      JOIN automations a ON a.id = av.automation_id
      LEFT JOIN machines m ON m.id = p.machine_id
      LEFT JOIN implantacoes_de_maquina i
             ON i.machine_id = p.machine_id AND i.chave = a.key AND i.versao = av.version
     WHERE p.python IS NOT NULL AND a.apagada_em IS NULL AND m.removida_em IS NULL
     ORDER BY p.python, m.name, a.name, av.version
    """
)


def usos_do_python(db: Session) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """``{versao_do_python: {automacoes: [...], maquinas: [...]}}``; cada máquina com a situação da implantação."""
    saida: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: {"automacoes": [], "maquinas": []})
    vistas: set[tuple[str, str, Any]] = set()
    for linha in db.execute(_USOS).mappings():
        uso = saida[linha["python"]]
        automacao = ("a", linha["python"], (linha["automation_id"], linha["versao"]))
        if automacao not in vistas:
            vistas.add(automacao)
            uso["automacoes"].append({"automation_id": linha["automation_id"], "nome": linha["automacao"],
                                      "versao": linha["versao"]})
        uso["maquinas"].append({
            "machine_id": linha["machine_id"], "nome": linha["maquina"] or linha["machine_id"],
            "automacao": linha["automacao"], "versao": linha["versao"],
            "situacao": linha["situacao"] or "aguardando", "codigo": linha["codigo"],
            "quando": linha["atualizada_em"].isoformat() if linha["atualizada_em"] else None,
        })
    return dict(saida)
