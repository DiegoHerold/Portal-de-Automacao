"""O formulário de uma pendência (ADR-080, 17/12/2026): ler o que a automação declarou e conferir as respostas.

A automação declara; o Portal monta a tela, confere aqui (nunca só no navegador) e grava no destino. Nada do que a
automação manda é executado: tipo, opções, faixa e formato são os do contrato ``automation-events/v1``.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

TIPOS = ("texto", "numero", "data", "escolha", "escolha_multipla", "sim_nao")
MAXIMO_DO_TEXTO = 500


def ler(atencao: dict[str, Any] | None) -> dict[str, Any] | None:
    """O formulário declarado, limpo (os campos sem tabela não valem); ``None`` sem formulário."""
    bruto = (atencao or {}).get("formulario")
    if not isinstance(bruto, dict):
        return None
    linhas = ((atencao or {}).get("tabela") or {}).get("linhas")
    campos = [c for c in (bruto.get("campos") or []) if isinstance(c, dict) and c.get("tipo") in TIPOS] \
        if isinstance(linhas, list) else []
    destino = bruto.get("destino") if isinstance(bruto.get("destino"), dict) else {"tipo": "resposta"}
    return {"titulo": bruto.get("titulo"), "orientacao": bruto.get("orientacao"), "contexto": bruto.get("contexto") or {},
            "campos": campos, "destino": destino, "cancelavel": bruto.get("cancelavel") is not False}


def _numero(valor: Any) -> float:
    if isinstance(valor, bool):
        raise ValueError
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor).strip()
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})*(,\d+)?", texto) or "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    return float(texto)


def _data(valor: Any) -> str:
    texto = str(valor).strip()
    for formato in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, formato).date().isoformat()
        except ValueError:
            continue
    raise ValueError


def _valor(campo: dict[str, Any], valor: Any) -> tuple[Any, str | None]:
    """``(valor guardado, erro)``: o valor convertido para o tipo, ou o porquê de não servir."""
    tipo, titulo = campo["tipo"], campo.get("titulo") or campo.get("chave")
    opcoes = {str(o.get("valor")) for o in campo.get("opcoes") or [] if isinstance(o, dict)}
    try:
        if tipo == "numero":
            numero = _numero(valor)
            if isinstance(campo.get("minimo"), (int, float)) and numero < campo["minimo"]:
                return None, f"{titulo}: no mínimo {campo['minimo']}."
            if isinstance(campo.get("maximo"), (int, float)) and numero > campo["maximo"]:
                return None, f"{titulo}: no máximo {campo['maximo']}."
            return (int(numero) if numero.is_integer() else numero), None
        if tipo == "data":
            return _data(valor), None
        if tipo == "sim_nao":
            if not isinstance(valor, bool):
                return None, f"{titulo}: escolha sim ou não."
            return valor, None
        if tipo == "escolha":
            texto = str(valor)
            return (texto, None) if texto in opcoes else (None, f"{titulo}: escolha uma das opções da lista.")
        if tipo == "escolha_multipla":
            escolhidos = [str(v) for v in valor] if isinstance(valor, list) else [str(valor)]
            if any(v not in opcoes for v in escolhidos):
                return None, f"{titulo}: escolha só opções da lista."
            return list(dict.fromkeys(escolhidos)), None
        texto = str(valor).strip()
        if len(texto) > MAXIMO_DO_TEXTO:
            return None, f"{titulo}: no máximo {MAXIMO_DO_TEXTO} caracteres."
        formato = campo.get("formato")
        if isinstance(formato, str) and formato and "(?" not in formato:
            try:
                if not re.fullmatch(formato, texto):
                    return None, f"{titulo}: não segue o formato esperado."
            except re.error:
                pass
        return texto, None
    except (TypeError, ValueError):
        return None, {"numero": f"{titulo}: informe um número.", "data": f"{titulo}: informe uma data (dd/mm/aaaa)."}.get(
            tipo, f"{titulo}: valor inválido.")


def _vazio(valor: Any) -> bool:
    return valor is None or valor == "" or valor == []


def conferir(formulario: dict[str, Any], quantas_linhas: int, respostas: Any, *, completo: bool,
             dispensadas: frozenset[int] = frozenset()) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, str]]]:
    """``(respostas limpas, erros)``, por linha e campo. ``completo`` exige os obrigatórios (menos nas linhas
    ``dispensadas``, ex.: já ignoradas); o rascunho só confere o que foi preenchido."""
    campos = {c["chave"]: c for c in formulario["campos"]}
    limpas: dict[str, dict[str, Any]] = {}
    erros: dict[str, dict[str, str]] = {}
    if respostas is None:
        respostas = {}
    if not isinstance(respostas, dict):
        return {}, {"_": {"_": "Respostas inválidas."}}
    for bruta, valores in respostas.items():
        linha = str(bruta)
        if not linha.isdigit() or int(linha) >= quantas_linhas or not isinstance(valores, dict):
            erros.setdefault(linha, {})["_"] = "Esta linha não existe na pendência."
            continue
        for chave, valor in valores.items():
            campo = campos.get(str(chave))
            if campo is None:
                erros.setdefault(linha, {})[str(chave)] = "Este campo não existe na pendência."
            elif not _vazio(valor):
                guardado, erro = _valor(campo, valor)
                if erro:
                    erros.setdefault(linha, {})[str(chave)] = erro
                else:
                    limpas.setdefault(linha, {})[str(chave)] = guardado
    if completo:
        for indice in range(quantas_linhas):
            if indice in dispensadas:
                continue
            for chave, campo in campos.items():
                if campo.get("obrigatorio") and chave not in limpas.get(str(indice), {}) \
                        and chave not in erros.get(str(indice), {}):
                    erros.setdefault(str(indice), {})[chave] = f"{campo.get('titulo') or chave}: preencha."
    return limpas, erros

