"""Configuração da automação (Fase 4, 10/12/2026): o que muda de uma máquina para outra (a pasta da Domínio, o caminho
de um programa), declarado em ``configuracao`` do automation.yaml.

- O Portal guarda a configuração **geral** da automação e a de cada **máquina**, que vale por cima da geral.
- Só campos declarados; valor vazio ou ``null`` é "sem valor" (não é guardado). Texto até 4000 caracteres.
- Nunca segredo: o campo com o nome de um segredo declarado não vale como configuração (senha fica no cofre).
- O estado desejado de cada máquina leva, em cada versão, a geral com a da máquina por cima, só com os campos que
  aquela versão declara (``para_a_versao``). O padrão do campo o Agent aplica, lendo o automation.yaml da versão; o
  obrigatório sem valor (nem padrão) deixa a implantação ``aguardando_configuracao``.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from modules.catalog.domain import formulario

TIPOS = formulario.TIPOS
FORMATO_CHAVE = re.compile(r"[a-z][a-z0-9_]{0,59}")
LIMITE_DE_CAMPOS = 60
LIMITE_DO_TEXTO = 4000
TEXTOS = ("texto", "texto_longo", "pasta", "email")


class ConfiguracaoInvalida(ValueError):
    """``campos``: ``{chave: mensagem}`` (vai em ``details.campos`` da resposta 422)."""

    def __init__(self, campos: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in campos.items()))
        self.campos = campos


@dataclass(frozen=True)
class CampoDeConfiguracao:
    chave: str
    rotulo: str
    tipo: str = "texto"
    obrigatorio: bool = False
    padrao: Any = None
    opcoes: tuple[Any, ...] = ()
    ajuda: str | None = None

    def publico(self) -> dict[str, Any]:
        return {"chave": self.chave, "rotulo": self.rotulo, "tipo": self.tipo, "obrigatorio": self.obrigatorio,
                "padrao": self.padrao, "opcoes": list(self.opcoes), "ajuda": self.ajuda}


def vazio(valor: Any) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def _nomes_de_segredo(manifesto: Mapping[str, Any]) -> set[str]:
    nomes: set[str] = set()
    for segredo in manifesto.get("segredos") or []:
        if isinstance(segredo, Mapping):
            nomes.add(str(segredo.get("chave") or ""))
            nomes.update(str(c) for c in segredo.get("campos") or [] if isinstance(c, str))
    return nomes


def campos_do_manifesto(manifesto: Any) -> list[CampoDeConfiguracao]:
    """Os campos de ``configuracao`` do automation.yaml de uma versão, na ordem declarada. O manifesto já passou pelo
    contrato ao publicar; aqui só se descarta o que não serve (chave repetida, inválida ou com nome de segredo)."""
    if not isinstance(manifesto, Mapping) or not isinstance(manifesto.get("configuracao"), list):
        return []
    segredos = _nomes_de_segredo(manifesto)
    campos: list[CampoDeConfiguracao] = []
    vistas: set[str] = set()
    for bruto in manifesto["configuracao"][:LIMITE_DE_CAMPOS]:
        if not isinstance(bruto, Mapping):
            continue
        chave = str(bruto.get("chave") or "")
        if not FORMATO_CHAVE.fullmatch(chave) or chave in vistas or chave in segredos:
            continue
        vistas.add(chave)
        tipo = str(bruto.get("tipo") or "texto")
        opcoes = tuple(o for o in bruto.get("opcoes") or [] if isinstance(o, (str, int, float)) and not isinstance(o, bool))
        ajuda = bruto.get("ajuda")
        campos.append(CampoDeConfiguracao(
            chave=chave, rotulo=str(bruto.get("rotulo") or chave)[:120], tipo=tipo if tipo in TIPOS else "texto",
            obrigatorio=bool(bruto.get("obrigatorio")), padrao=bruto.get("padrao"), opcoes=opcoes,
            ajuda=str(ajuda)[:500] if isinstance(ajuda, str) and ajuda.strip() else None))
    return campos


def converter(campo: CampoDeConfiguracao, valor: Any) -> Any:
    """O valor no tipo do campo. ``ValueError`` com a mensagem para a pessoa."""
    tipo = campo.tipo
    if tipo in TEXTOS:
        if isinstance(valor, bool) or not isinstance(valor, (str, int, float)):
            raise ValueError("use um texto")
        texto = str(valor).strip()
        if len(texto) > LIMITE_DO_TEXTO:
            raise ValueError(f"até {LIMITE_DO_TEXTO} caracteres")
        if tipo == "email" and not formulario.EMAIL.fullmatch(texto):
            raise ValueError("e-mail inválido")
        return texto
    if tipo == "inteiro":
        if isinstance(valor, bool):
            raise ValueError("use um número inteiro")
        if isinstance(valor, float):
            if not valor.is_integer():
                raise ValueError("use um número inteiro")
            return int(valor)
        try:
            return int(str(valor).strip())
        except ValueError:
            raise ValueError("use um número inteiro") from None
    if tipo == "numero":
        if isinstance(valor, (dict, list)):
            raise ValueError("use um número")
        numero = formulario.converter(formulario.Campo(campo.chave, campo.rotulo, "numero"), valor)
        if not math.isfinite(numero):
            raise ValueError("use um número")
        return numero
    if tipo == "lista":
        if isinstance(valor, (dict, list, bool)):
            raise ValueError("escolha uma das opções")
        for opcao in campo.opcoes:
            if valor == opcao or str(valor).strip() == str(opcao):
                return opcao
        raise ValueError(f"escolha uma das opções: {', '.join(str(o) for o in campo.opcoes)}")
    if tipo == "json":
        if isinstance(valor, str):
            try:
                valor = json.loads(valor)
            except ValueError:
                raise ValueError("JSON inválido") from None
        try:
            texto = json.dumps(valor, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError):
            raise ValueError("JSON inválido") from None
        if len(texto) > LIMITE_DO_TEXTO:
            raise ValueError(f"até {LIMITE_DO_TEXTO} caracteres")
        return valor
    if isinstance(valor, (dict, list)):
        raise ValueError("valor inválido")
    # sim_nao, data e mes_ano: as mesmas regras do formulário (aceita a forma brasileira).
    return formulario.converter(formulario.Campo(campo.chave, campo.rotulo, tipo), valor)


def conferir_valores(campos: Iterable[CampoDeConfiguracao], recebidos: Any) -> dict[str, Any]:
    """Os valores que se guardam: só campos declarados, no tipo do campo, sem os vazios. Obrigatório não é exigido
    aqui: a geral pode deixar o campo para a máquina (e o Agent avisa o que faltar)."""
    if recebidos is None:
        recebidos = {}
    if not isinstance(recebidos, Mapping):
        raise ConfiguracaoInvalida({"valores": "envie um objeto"})
    por_chave = {c.chave: c for c in campos}
    erros: dict[str, str] = {}
    saida: dict[str, Any] = {}
    for chave, valor in recebidos.items():
        campo = por_chave.get(str(chave))
        if campo is None:
            erros[str(chave)[:80]] = "campo não declarado na configuração desta automação"
            continue
        if vazio(valor):
            continue
        try:
            saida[campo.chave] = converter(campo, valor)
        except ValueError as exc:
            erros[campo.chave] = str(exc)
    if erros:
        raise ConfiguracaoInvalida(erros)
    return saida


_AUSENTE = object()


def chaves_alteradas(antes: Mapping[str, Any] | None, depois: Mapping[str, Any] | None) -> list[str]:
    """As chaves que ganharam, perderam ou mudaram de valor (a auditoria guarda só isto, nunca os valores)."""
    antes, depois = dict(antes or {}), dict(depois or {})
    return sorted(k for k in set(antes) | set(depois) if antes.get(k, _AUSENTE) != depois.get(k, _AUSENTE))



def para_a_versao(manifesto: Any, geral: Mapping[str, Any] | None,
                  da_maquina: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """O ``configuracao`` de uma versão no estado desejado de uma máquina: ``{"valores": {...}}`` com a geral e a da
    máquina por cima, só os campos que esta versão declara, no tipo dela. ``None`` quando a versão não declara campo.
    Valor que não serve no tipo desta versão (o campo mudou de tipo) fica de fora: o Agent avisa se for obrigatório."""
    campos = campos_do_manifesto(manifesto)
    if not campos:
        return None
    juntos = {**dict(geral or {}), **dict(da_maquina or {})}
    valores: dict[str, Any] = {}
    for campo in campos:
        valor = juntos.get(campo.chave)
        if vazio(valor):
            continue
        try:
            valores[campo.chave] = converter(campo, valor)
        except ValueError:
            continue
    return {"valores": valores}
