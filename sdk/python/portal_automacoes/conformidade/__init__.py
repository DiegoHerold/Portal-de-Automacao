"""Validador de conformidade: confere se um projeto de automação segue o padrão do Portal.

    portal-automacoes validar [pasta] [--corrigir] [--json]

Confere o ``automation.yaml`` contra o contrato oficial (``contracts/manifests``), se a entrada existe, se o código usa
o SDK, se as etapas do código estão declaradas, as dependências, o ``.python-version``, segredos e caminhos fixos.
Cada achado diz o arquivo, a linha, o problema e como resolver. ``--corrigir`` aplica só o que não tem risco (criar o
``.python-version``, declarar o SDK mínimo e as etapas usadas). Sai com 1 se houver algum erro.

Os mesmos códigos valem para a skill e para o Portal: o que o validador aponta não depende de alguém ler a
documentação.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .achado import AVISO, ERRO, Achado
from .projeto import ler, ler_codigo

__all__ = ["AVISO", "ERRO", "Achado", "Resultado", "como_json", "formatar", "validar"]


@dataclass
class Resultado:
    pasta: Path
    achados: list[Achado]
    corrigidos: list[str] = field(default_factory=list)
    automacao: dict[str, Any] = field(default_factory=dict)

    @property
    def erros(self) -> list[Achado]:
        return [a for a in self.achados if a.gravidade == ERRO]

    @property
    def avisos(self) -> list[Achado]:
        return [a for a in self.achados if a.gravidade == AVISO]

    @property
    def ok(self) -> bool:
        return not self.erros

    def codigos(self) -> set[str]:
        return {a.codigo for a in self.achados}

    def como_dict(self) -> dict[str, Any]:
        return {"pasta": str(self.pasta), "ok": self.ok, "automacao": self.automacao, "corrigidos": self.corrigidos,
                "erros": len(self.erros), "avisos": len(self.avisos), "achados": [a.como_dict() for a in self.achados]}


def validar(pasta: Path | str = ".", corrigir: bool = False) -> Resultado:
    from .regras import conferir

    projeto = ler(Path(pasta))
    achados = conferir(projeto, ler_codigo(projeto))
    corrigidos: list[str] = []
    if corrigir and any(a.corrigivel for a in achados):
        from .correcoes import corrigir as aplicar

        corrigidos = aplicar(projeto, achados)
        if corrigidos:
            projeto = ler(Path(pasta))
            achados = conferir(projeto, ler_codigo(projeto))
    identidade = projeto.identidade
    automacao = {k: identidade.get(k) for k in ("id", "name", "version") if identidade.get(k) is not None}
    return Resultado(projeto.pasta, achados, corrigidos, automacao)


def formatar(resultado: Resultado, completo: bool = False) -> str:
    from .regras import limitar

    a = resultado.automacao
    titulo = f"{a.get('name') or a.get('id') or resultado.pasta.name}"
    if a.get("id"):
        titulo += f" ({a['id']} {a.get('version') or ''})".replace(" )", ")")
    linhas = [titulo, ""]
    for feita in resultado.corrigidos:
        linhas.append(f"CORRIGIDO  {feita}")
    if resultado.corrigidos:
        linhas.append("")
    ordenados = sorted(resultado.achados, key=lambda x: (x.gravidade != ERRO, x.arquivo or "", x.linha or 0))
    for achado in ordenados if completo else limitar(ordenados):
        onde = f"  {achado.onde}" if achado.onde else ""
        linhas.append(f"{achado.gravidade.upper():5} [{achado.codigo}]{onde}")
        linhas.append(f"      {achado.mensagem}")
        if achado.sugestao:
            linhas.append(f"      Como resolver: {achado.sugestao}" + (" (--corrigir faz isso)" if achado.corrigivel else ""))
    if not resultado.achados:
        linhas.append("Tudo no padrão.")
    corrigiveis = sum(1 for x in resultado.achados if x.corrigivel)
    resumo = f"{len(resultado.erros)} erro(s), {len(resultado.avisos)} aviso(s)"
    if corrigiveis:
        resumo += f"; {corrigiveis} se resolve(m) com --corrigir"
    linhas += ["", resumo + (". Pode publicar." if resultado.ok else ". Corrija os erros antes de publicar.")]
    return "\n".join(linhas)


def como_json(resultado: Resultado) -> str:
    return json.dumps(resultado.como_dict(), ensure_ascii=False, indent=2)
