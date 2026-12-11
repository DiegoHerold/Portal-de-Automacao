"""Campos de uma automação (Fase 7): o que se informa ao pedir e o que se guarda em cada item.

Cada automação tem entradas diferentes. O Portal guarda e edita livremente (decisão de
11/11/2026): o manifesto só sugere os campos iniciais. Dois conjuntos:

- ``entrada``: o que se informa ao acionar (ex.: competência, modo);
- ``colunas``: o que cada item guarda (ex.: da empresa, pasta de destino e e-mail).

Aqui ficam as regras: campo válido, valor convertido para o tipo do campo (aceita a forma
brasileira, como ``1,5`` e ``31/10/2026``), padrão aplicado e obrigatório conferido. Campo
criado no Portal chega à automação no pedido; ela só faz algo com ele se o código ler.

Campo ``json`` com ``estrutura`` é uma lista de registros com colunas conhecidas (ex.: as
rubricas ignoradas de uma empresa: código e descrição). A tela mostra uma tabela para
preencher, e cada linha é conferida coluna a coluna.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

TIPOS = ("texto", "texto_longo", "numero", "inteiro", "sim_nao", "data", "mes_ano", "lista", "email", "pasta", "json")
SUBTIPOS = ("texto", "inteiro", "numero")  # colunas de uma lista de registros
FORMATO_CHAVE = re.compile(r"[a-z][a-z0-9_]{0,59}")
FORMATO_SUBCHAVE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,59}")
LIMITE_CAMPOS = 60
LIMITE_OPCOES = 100
LIMITE_TEXTO = 2000
LIMITE_TEXTO_LONGO = 20000
LIMITE_ESTRUTURA = 10
LIMITE_REGISTROS = 5000
ORIGEM_AUTOMACAO, ORIGEM_PORTAL = "automacao", "portal"
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
SIM = ("sim", "s", "true", "1", "yes", "verdadeiro")
NAO = ("nao", "não", "n", "false", "0", "no", "falso")


class FormularioInvalido(ValueError):
    def __init__(self, campos: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in campos.items()))
        self.campos = campos


@dataclass(frozen=True)
class Subcampo:
    """Uma coluna de uma lista de registros (ex.: o código da rubrica)."""

    chave: str
    rotulo: str
    tipo: str = "texto"
    obrigatorio: bool = False

    def publico(self) -> dict[str, Any]:
        return {"chave": self.chave, "rotulo": self.rotulo, "tipo": self.tipo, "obrigatorio": self.obrigatorio}


@dataclass(frozen=True)
class Campo:
    chave: str
    rotulo: str
    tipo: str = "texto"
    obrigatorio: bool = False
    padrao: Any = None
    opcoes: tuple[str, ...] = ()
    ajuda: str | None = None
    afeta_trabalho: bool = False  # coluna de item que muda o tempo do trabalho (estimativa)
    origem: str = "portal"  # "automacao": a automação declarou (Fase 8); "portal": alguém criou na tela
    fora_de_uso: bool = False  # a automação declarou antes e deixou de mandar (não apaga: só avisa)
    estrutura: tuple[Subcampo, ...] = ()  # só no tipo json: as colunas de cada registro da lista

    def publico(self) -> dict[str, Any]:
        saida = {"chave": self.chave, "rotulo": self.rotulo, "tipo": self.tipo, "obrigatorio": self.obrigatorio,
                 "padrao": self.padrao, "opcoes": list(self.opcoes), "ajuda": self.ajuda,
                 "afeta_trabalho": self.afeta_trabalho, "origem": self.origem, "fora_de_uso": self.fora_de_uso}
        if self.estrutura:
            saida["estrutura"] = [s.publico() for s in self.estrutura]
        return saida


def _vazio(valor: Any) -> bool:
    return valor is None or (isinstance(valor, str) and not valor.strip())


def converter(campo: Campo, valor: Any) -> Any:
    """Valor no tipo do campo. ``ValueError`` com a mensagem para a pessoa."""
    tipo = campo.tipo
    if tipo in ("texto", "texto_longo", "pasta"):
        texto = str(valor).strip()
        limite = LIMITE_TEXTO_LONGO if tipo == "texto_longo" else LIMITE_TEXTO
        if len(texto) > limite:
            raise ValueError(f"até {limite} caracteres")
        return texto
    if tipo == "email":
        texto = str(valor).strip()
        if not EMAIL.fullmatch(texto):
            raise ValueError("e-mail inválido")
        return texto
    if tipo == "inteiro":
        if isinstance(valor, bool):
            raise ValueError("use um número inteiro")
        try:
            return int(str(valor).strip())
        except ValueError:
            raise ValueError("use um número inteiro") from None
    if tipo == "numero":
        if isinstance(valor, bool):
            raise ValueError("use um número")
        if isinstance(valor, (int, float)):
            return valor
        texto = str(valor).strip().replace(" ", "")
        if "," in texto:  # forma brasileira: 1.234,5
            texto = texto.replace(".", "").replace(",", ".")
        try:
            return float(texto)
        except ValueError:
            raise ValueError("use um número") from None
    if tipo == "sim_nao":
        if isinstance(valor, bool):
            return valor
        texto = str(valor).strip().lower()
        if texto in SIM:
            return True
        if texto in NAO:
            return False
        raise ValueError("use sim ou não")
    if tipo == "data":
        texto = str(valor).strip()
        m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", texto)
        try:
            dia = date(int(m[3]), int(m[2]), int(m[1])) if m else date.fromisoformat(texto)
        except ValueError:
            raise ValueError("data inválida (use dd/mm/aaaa)") from None
        return dia.isoformat()
    if tipo == "mes_ano":
        texto = str(valor).strip()
        m = (re.fullmatch(r"(\d{1,2})/(\d{4})", texto) or re.fullmatch(r"(\d{2})(\d{4})", texto))
        if m:
            mes, ano = int(m[1]), int(m[2])
        else:
            m = re.fullmatch(r"(\d{4})-(\d{2})", texto)
            if not m:
                raise ValueError("use MM/AAAA")
            ano, mes = int(m[1]), int(m[2])
        if not 1 <= mes <= 12 or not 1900 <= ano <= 2999:
            raise ValueError("use MM/AAAA")
        return f"{mes:02d}/{ano}"
    if tipo == "lista":
        texto = str(valor).strip()
        if texto not in campo.opcoes:
            raise ValueError(f"escolha uma das opções: {', '.join(campo.opcoes)}")
        return texto
    if tipo == "json":
        return _registros(campo, valor) if campo.estrutura else valor
    raise ValueError(f"tipo desconhecido: {tipo}")


def _registros(campo: Campo, valor: Any) -> list[dict[str, Any]]:
    """Lista de registros conferida coluna a coluna. Linha toda em branco sai; o que não é
    coluna fica como veio (não perde dado que a automação guardou)."""
    if isinstance(valor, str):
        try:
            valor = json.loads(valor)
        except ValueError:
            raise ValueError("envie uma lista") from None
    if not isinstance(valor, list):
        raise ValueError("envie uma lista")
    if len(valor) > LIMITE_REGISTROS:
        raise ValueError(f"até {LIMITE_REGISTROS} linhas")
    colunas = {s.chave for s in campo.estrutura}
    saida = []
    for n, linha in enumerate(valor, 1):
        if not isinstance(linha, dict):
            raise ValueError(f"linha {n}: cada linha é um registro")
        if all(_vazio(linha.get(s.chave)) for s in campo.estrutura) and not set(linha) - colunas:
            continue
        nova = dict(linha)
        for s in campo.estrutura:
            bruto = linha.get(s.chave)
            if _vazio(bruto):
                if s.obrigatorio:
                    raise ValueError(f"linha {n}, {s.rotulo}: obrigatório")
                if s.tipo != "texto":
                    nova.pop(s.chave, None)
                continue
            try:
                nova[s.chave] = converter(Campo(s.chave, s.rotulo, s.tipo), bruto)
            except ValueError as exc:
                raise ValueError(f"linha {n}, {s.rotulo}: {exc}") from None
        saida.append(nova)
    return saida


def _campo(bruto: Any, posicao: int, erros: dict[str, str]) -> Campo | None:
    onde = f"campos[{posicao}]"
    if not isinstance(bruto, dict):
        erros[onde] = "cada campo é um objeto"
        return None
    chave = str(bruto.get("chave") or "").strip()
    rotulo = str(bruto.get("rotulo") or "").strip()
    tipo = str(bruto.get("tipo") or "texto").strip()
    falhou = False
    if not FORMATO_CHAVE.fullmatch(chave):
        erros[f"{onde}.chave"] = "letras minúsculas, números e _ (começa com letra, até 60)"
        falhou = True
    if not rotulo or len(rotulo) > 120:
        erros[f"{onde}.rotulo"] = "informe o nome (até 120 caracteres)"
        falhou = True
    if tipo not in TIPOS:
        erros[f"{onde}.tipo"] = f"tipo desconhecido: {tipo}"
        return None
    opcoes: tuple[str, ...] = ()
    if tipo == "lista":
        brutas = bruto.get("opcoes") or []
        opcoes = tuple(dict.fromkeys(str(o).strip() for o in brutas if not _vazio(o))) if isinstance(brutas, list) else ()
        if not 1 <= len(opcoes) <= LIMITE_OPCOES:
            erros[f"{onde}.opcoes"] = f"uma lista precisa de 1 a {LIMITE_OPCOES} opções"
            falhou = True
    ajuda = bruto.get("ajuda")
    ajuda = str(ajuda).strip()[:300] if not _vazio(ajuda) else None
    estrutura: tuple[Subcampo, ...] = ()
    if tipo == "json" and bruto.get("estrutura"):
        lida = _estrutura(bruto.get("estrutura"))
        if isinstance(lida, str):
            erros[f"{onde}.estrutura"] = lida
            falhou = True
        else:
            estrutura = lida
    if falhou:
        return None
    origem = ORIGEM_AUTOMACAO if bruto.get("origem") == ORIGEM_AUTOMACAO else ORIGEM_PORTAL
    campo = Campo(chave, rotulo, tipo, bool(bruto.get("obrigatorio")), None, opcoes, ajuda,
                  bool(bruto.get("afeta_trabalho")), origem, bool(bruto.get("fora_de_uso")), estrutura)
    padrao = bruto.get("padrao")
    if not _vazio(padrao):
        try:
            padrao = converter(campo, padrao)
        except ValueError as exc:
            erros[f"{onde}.padrao"] = str(exc)
            return None
        campo = replace(campo, padrao=padrao)
    return campo


def _estrutura(brutos: Any) -> tuple[Subcampo, ...] | str:
    """As colunas de uma lista de registros, ou o motivo da recusa."""
    if not isinstance(brutos, list) or not 1 <= len(brutos) <= LIMITE_ESTRUTURA:
        return f"de 1 a {LIMITE_ESTRUTURA} colunas"
    saida: list[Subcampo] = []
    for bruto in brutos:
        chave = str(bruto.get("chave") or "").strip() if isinstance(bruto, dict) else ""
        if not FORMATO_SUBCHAVE.fullmatch(chave) or any(s.chave == chave for s in saida):
            return f"coluna inválida ou repetida: {chave or '?'}"
        tipo = str(bruto.get("tipo") or "texto")
        if tipo not in SUBTIPOS:
            return f"tipo de coluna desconhecido: {tipo}"
        rotulo = str(bruto.get("rotulo") or "").strip()[:60] or chave.replace("_", " ").capitalize()
        saida.append(Subcampo(chave, rotulo, tipo, bool(bruto.get("obrigatorio"))))
    return tuple(saida)


def validar_campos(brutos: Any) -> list[Campo]:
    """Campos prontos para guardar, na ordem recebida."""
    if not isinstance(brutos, list):
        raise FormularioInvalido({"campos": "envie uma lista de campos"})
    if len(brutos) > LIMITE_CAMPOS:
        raise FormularioInvalido({"campos": f"até {LIMITE_CAMPOS} campos"})
    erros: dict[str, str] = {}
    campos: list[Campo] = []
    vistos: set[str] = set()
    for posicao, bruto in enumerate(brutos):
        campo = _campo(bruto, posicao, erros)
        if campo is None:
            continue
        if campo.chave in vistos:
            erros[f"campos[{posicao}].chave"] = f"chave repetida: {campo.chave}"
            continue
        vistos.add(campo.chave)
        campos.append(campo)
    if erros:
        raise FormularioInvalido(erros)
    return campos


def valores(campos: Iterable[Campo], recebidos: Any, *, manter_extras: bool = False) -> dict[str, Any]:
    """Valores conferidos: padrão aplicado, obrigatório exigido, tipo convertido.

    ``manter_extras``: chaves que não são campos ficam como vieram (colunas de item apagadas
    no Portal não apagam o dado). Sem isso, chave desconhecida é erro (entrada do pedido)."""
    if recebidos is None:
        recebidos = {}
    if not isinstance(recebidos, dict):
        raise FormularioInvalido({"valores": "envie um objeto"})
    lista = list(campos)
    conhecidos = {c.chave for c in lista}
    erros: dict[str, str] = {}
    saida: dict[str, Any] = {}
    if manter_extras:
        saida.update({k: v for k, v in recebidos.items() if k not in conhecidos})
    else:
        for chave in recebidos:
            if chave not in conhecidos:
                erros[str(chave)] = "campo desconhecido nesta automação"
    for campo in lista:
        valor = recebidos.get(campo.chave)
        if _vazio(valor):
            valor = campo.padrao
        if _vazio(valor):
            if campo.obrigatorio and not campo.fora_de_uso:  # a automação não usa mais: não exige
                erros[campo.chave] = "obrigatório"
            continue
        try:
            saida[campo.chave] = converter(campo, valor)
        except ValueError as exc:
            erros[campo.chave] = str(exc)
    if erros:
        raise FormularioInvalido(erros)
    return saida


# -- ponte com JSON Schema (manifesto e validação dos itens) -----------------------------------

def de_esquema_json(esquema: Any, afetam_trabalho: Iterable[str] = ()) -> list[Campo]:
    """Campos sugeridos a partir do JSON Schema do manifesto (ponto de partida)."""
    if not isinstance(esquema, dict):
        return []
    propriedades = esquema.get("properties") if isinstance(esquema.get("properties"), dict) else {}
    obrigatorios = set(esquema.get("required") or [])
    trabalho = set(afetam_trabalho)
    campos = []
    for chave, prop in propriedades.items():
        if not isinstance(prop, dict) or not FORMATO_CHAVE.fullmatch(str(chave)):
            continue
        tipo_json, formato = prop.get("type"), prop.get("format")
        if prop.get("enum"):
            tipo = "lista"
        elif tipo_json == "boolean":
            tipo = "sim_nao"
        elif tipo_json == "integer":
            tipo = "inteiro"
        elif tipo_json == "number":
            tipo = "numero"
        elif tipo_json == "string":
            tipo = {"date": "data", "email": "email"}.get(formato, "texto")
        else:
            tipo = "json"
        campos.append(Campo(str(chave), str(prop.get("title") or chave), tipo, chave in obrigatorios,
                            prop.get("default"), tuple(str(o) for o in prop.get("enum") or ()),
                            prop.get("description"), chave in trabalho, ORIGEM_AUTOMACAO,
                            estrutura=_estrutura_do_esquema(prop) if tipo == "json" else ()))
    return campos


def _estrutura_do_esquema(prop: dict[str, Any]) -> tuple[Subcampo, ...]:
    """Lista de objetos no JSON Schema (``type: array`` com ``items.properties``) vira uma lista
    de registros; qualquer outra coisa continua JSON livre."""
    itens = prop.get("items")
    if prop.get("type") != "array" or not isinstance(itens, dict) or not isinstance(itens.get("properties"), dict):
        return ()
    obrigatorias = set(itens.get("required") or [])
    tipos = {"integer": "inteiro", "number": "numero"}
    lida = _estrutura([{"chave": k, "rotulo": p.get("title") if isinstance(p, dict) else None,
                        "tipo": tipos.get(p.get("type"), "texto") if isinstance(p, dict) else "texto",
                        "obrigatorio": k in obrigatorias} for k, p in itens["properties"].items()])
    return () if isinstance(lida, str) else lida


def completar_estrutura(campos: Iterable[Campo], sugeridos: Iterable[Campo]) -> list[Campo]:
    """Lista JSON gravada antes de o Portal conhecer listas de registros (sem ``estrutura``) pega
    as colunas que o manifesto da automação declara para ela."""
    vindos = {c.chave: c.estrutura for c in sugeridos if c.estrutura}
    return [replace(c, estrutura=vindos[c.chave]) if c.tipo == "json" and not c.estrutura and c.chave in vindos else c
            for c in campos]


def para_esquema_json(campos: Iterable[Campo]) -> dict[str, Any]:
    """JSON Schema equivalente, para a validação de itens que já existe (Fase 5)."""
    tipos = {"numero": {"type": "number"}, "inteiro": {"type": "integer"}, "sim_nao": {"type": "boolean"}, "json": {}}
    propriedades: dict[str, Any] = {}
    obrigatorios = []
    for c in campos:
        prop = dict(tipos.get(c.tipo, {"type": "string"}))
        if c.tipo == "lista":
            prop["enum"] = list(c.opcoes)
        prop["title"] = c.rotulo
        propriedades[c.chave] = prop
        if c.obrigatorio:
            obrigatorios.append(c.chave)
    esquema: dict[str, Any] = {"type": "object", "properties": propriedades}
    if obrigatorios:
        esquema["required"] = obrigatorios
    return esquema


def de_guardados(brutos: Any) -> list[Campo]:
    """Campos já guardados no banco (válidos quando gravados)."""
    return validar_campos(brutos or [])


@dataclass
class Formulario:
    entrada: list[Campo] = field(default_factory=list)
    colunas: list[Campo] = field(default_factory=list)
    origem: str = "manifesto"  # manifesto | portal


# -- junção com o que a automação declara (Fase 8) ----------------------------------------------

def da_automacao(campos: Iterable[Campo]) -> list[Campo]:
    """Os mesmos campos, marcados como declarados pela automação."""
    return [replace(c, origem=ORIGEM_AUTOMACAO, fora_de_uso=False) for c in campos]


def entrada_do_manifesto(manifesto: Any) -> list[Campo]:
    """As entradas que o manifesto da versão sugere. A versão guarda o ``automation.yaml`` como foi escrito: o campo
    é ``parametros`` (o nome do contrato) ou ``parameters`` (o nome antigo), como em ``parse_automation_manifest``.
    Manifesto com campos fora do formato não sugere nenhum (a tela continua editável)."""
    dados = manifesto if isinstance(manifesto, dict) else {}
    try:
        return da_automacao(validar_campos(dados.get("parametros", dados.get("parameters")) or []))
    except ValueError:
        return []


def manter_marcas(atuais: Iterable[Campo], editados: Iterable[Campo]) -> list[Campo]:
    """Edição no Portal: ``origem`` e ``fora_de_uso`` vêm do que está gravado, nunca do navegador.
    Campo novo criado na tela é do Portal; a automação não o marca como fora de uso."""
    gravados = {c.chave: c for c in atuais}
    saida = []
    for c in editados:
        antes = gravados.get(c.chave)
        # A estrutura de uma lista é da automação (a tela não edita): fica a gravada se o tipo continua json.
        estrutura = antes.estrutura if antes and c.tipo == "json" and antes.tipo == "json" else c.estrutura
        saida.append(replace(c, origem=antes.origem if antes else ORIGEM_PORTAL,
                             fora_de_uso=antes.fora_de_uso if antes else False,
                             estrutura=estrutura if c.tipo == "json" else ()))
    return saida


def juntar(atuais: Iterable[Campo], declarados: Iterable[Campo]) -> tuple[list[Campo], dict[str, list[str]]]:
    """Campos depois que a automação se declara (decisão de 11/11/2026: só acrescenta).

    - campo novo da automação entra no fim, marcado como dela;
    - campo que já existe fica como está no Portal (nome, padrão, ajuda editados valem); só
      as colunas de uma lista de registros (``estrutura``) seguem a automação, que é dona do dado;
    - campo da automação que ela deixou de mandar fica ``fora_de_uso`` (não apaga);
    - campo criado no Portal nunca é tocado.
    Devolve os campos e o que mudou (``novos``, ``fora_de_uso``, ``voltaram``)."""
    lista = list(atuais)
    vindos = {c.chave: c for c in declarados}
    saida: list[Campo] = []
    mudou: dict[str, list[str]] = {"novos": [], "fora_de_uso": [], "voltaram": []}
    for c in lista:
        if c.chave in vindos:
            if c.fora_de_uso:
                mudou["voltaram"].append(c.chave)
            vindo = vindos[c.chave]
            estrutura = vindo.estrutura if c.tipo == "json" and vindo.tipo == "json" and vindo.estrutura else c.estrutura
            saida.append(replace(c, fora_de_uso=False, estrutura=estrutura))
        elif c.origem == ORIGEM_AUTOMACAO and not c.fora_de_uso:
            mudou["fora_de_uso"].append(c.chave)
            saida.append(replace(c, fora_de_uso=True))
        else:
            saida.append(c)
    conhecidas = {c.chave for c in lista}
    for chave, c in vindos.items():
        if chave not in conhecidas:
            saida.append(replace(c, origem=ORIGEM_AUTOMACAO, fora_de_uso=False))
            mudou["novos"].append(chave)
    return saida, mudou
