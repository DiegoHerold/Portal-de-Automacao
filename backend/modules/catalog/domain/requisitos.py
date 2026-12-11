"""Requisitos da automação: as variáveis de ambiente e os segredos que ela usa (Agent 0.5.0, 10/12/2026).

A análise (``portal_automacoes.requisitos``, formato ``biason-requisitos/1``) sai do pacote quando ele é preparado
para publicar e fica na versão. Daqui sai o **plano do ambiente**: cada variável que o Agent põe no processo da
automação (nos testes de prontidão e nas execuções) e de onde vem o valor, sempre um campo de um segredo do cofre:

- variável que a automação lê de um segredo dela (``fornecida_por``): o campo daquele segredo (ex.: ``dominio.senha``
  vira ``DOMINIO_DB_PASSWORD``);
- as outras: o campo ``<variavel em minúsculas>`` do segredo próprio da automação, ``ambiente.<chave>``; a variável
  sensível vira campo oculto.

A pessoa não digita nomes: só os valores e, se quiser, "não usar" numa variável ou segredo opcional. A marca do
ambiente (``marca``) muda quando muda o plano ou a versão de um segredo dele: o Agent refaz os testes de prontidão.
O valor nunca passa por aqui.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from typing import Any

FORMATO_DA_ANALISE = "biason-requisitos/1"
FORMATO_DO_PLANO = "biason-variaveis/1"
PREFIXO_DO_PROPRIO = "ambiente."
SUFIXO_DA_MAQUINA = ".maquina."
CAMPO = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
NOME_DA_VARIAVEL = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,99}$")
SEGREDO = re.compile(r"^[a-z0-9][a-z0-9._-]{0,159}$")
_SENSIVEIS = ("senha", "password", "passwd", "pwd", "secret", "segredo", "token", "chave", "key", "credencial",
              "credential", "apikey", "api_key", "private")
LIMITE_DE_VARIAVEIS = 60
LIMITE_DE_SEGREDOS = 20
LIMITE_DE_EXTRAS = 30


class RequisitosInvalidos(ValueError):
    pass


def segredo_proprio(chave_da_automacao: str) -> str:
    return f"{PREFIXO_DO_PROPRIO}{chave_da_automacao}"


def segredo_da_maquina(chave: str, machine_id: str) -> str:
    """O mesmo segredo, só para uma máquina (vale por cima do geral, campo a campo)."""
    sufixo = re.sub(r"[^a-z0-9._-]", "-", str(machine_id).lower())[:60]
    return f"{chave}{SUFIXO_DA_MAQUINA}{sufixo}"


def campo_da_variavel(nome: str) -> str:
    """``EMAIL_ADMIN`` → ``email_admin`` (o nome do campo no segredo próprio)."""
    campo = re.sub(r"[^a-z0-9_]", "_", nome.lower()).strip("_") or "valor"
    if not campo[0].isalpha():
        campo = f"v_{campo}"
    return campo[:40]


def parece_sensivel(nome: str) -> bool:
    texto = nome.lower()
    return any(p in texto for p in _SENSIVEIS)


@dataclass(frozen=True)
class VariavelDoPlano:
    nome: str
    segredo: str
    campo: str
    sensivel: bool
    obrigatorio: bool
    usar: bool
    descricao: str | None = None
    origem: str = "analise"  # ou "pessoa" (acrescentada à mão)
    na_execucao: bool | None = None

    def como_dict(self) -> dict[str, Any]:
        return {"nome": self.nome, "segredo": self.segredo, "campo": self.campo, "sensivel": self.sensivel,
                "obrigatorio": self.obrigatorio, "usar": self.usar, "descricao": self.descricao, "origem": self.origem,
                "na_execucao": self.na_execucao}


@dataclass(frozen=True)
class SegredoDoPlano:
    chave: str
    nome: str
    campos: tuple[tuple[str, bool], ...]  # (campo, oculto)
    obrigatorio: bool
    usar: bool
    proprio: bool
    declarado: bool = False

    def como_dict(self) -> dict[str, Any]:
        return {"chave": self.chave, "nome": self.nome, "campos": [{"nome": c, "oculto": o} for c, o in self.campos],
                "obrigatorio": self.obrigatorio, "usar": self.usar, "proprio": self.proprio, "declarado": self.declarado}


@dataclass(frozen=True)
class Plano:
    variaveis: tuple[VariavelDoPlano, ...]
    segredos: tuple[SegredoDoPlano, ...]
    divergencias: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def como_dict(self) -> dict[str, Any]:
        return {"formato": FORMATO_DO_PLANO, "variaveis": [v.como_dict() for v in self.variaveis],
                "segredos": [s.como_dict() for s in self.segredos], "divergencias": list(self.divergencias)}

    def em_uso(self) -> list[VariavelDoPlano]:
        usados = {s.chave for s in self.segredos if s.usar}
        return [v for v in self.variaveis if v.usar and v.segredo in usados]

    def campos_por_segredo(self) -> dict[str, list[str]]:
        """Os campos que o plano espera de cada segredo em uso (o que a situação e o Agent conferem)."""
        saida: dict[str, list[str]] = {}
        for segredo in self.segredos:
            if segredo.usar:
                saida[segredo.chave] = [c for c, _ in segredo.campos]
        return saida

    def para_o_agent(self, versoes: dict[str, int | None]) -> dict[str, Any] | None:
        """O item ``ambiente`` do estado desejado: nomes, de onde vem cada um e a marca. Nunca valores."""
        variaveis = [{"nome": v.nome, "segredo": v.segredo, "campo": v.campo, "obrigatorio": v.obrigatorio}
                     for v in self.em_uso()]
        if not variaveis:
            return None
        return {"marca": marca(variaveis, versoes), "variaveis": variaveis}


def marca(variaveis: list[dict[str, Any]], versoes: dict[str, int | None]) -> str:
    """SHA-256 do JSON canônico do plano em uso e das versões dos segredos (a do geral e a da máquina, se houver)."""
    texto = json.dumps({"variaveis": variaveis, "versoes": dict(sorted(versoes.items()))}, sort_keys=True,
                       ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def validar_decisoes(bruto: Any) -> dict[str, Any]:
    """``{"variaveis": {NOME: {"usar": bool}}, "segredos": {chave: {"usar": bool}}, "extras": [{"nome", "sensivel",
    "descricao"}]}``: o que a pessoa decidiu sobre a análise. Tudo opcional."""
    if bruto is None:
        return {"variaveis": {}, "segredos": {}, "extras": []}
    if not isinstance(bruto, dict):
        raise RequisitosInvalidos("decisoes: envie um objeto.")
    variaveis: dict[str, dict[str, bool]] = {}
    for nome, decisao in (bruto.get("variaveis") or {}).items():
        if not NOME_DA_VARIAVEL.match(str(nome)) or not isinstance(decisao, dict) or not isinstance(decisao.get("usar"), bool):
            raise RequisitosInvalidos(f"decisão da variável {nome}: envie {{\"usar\": true|false}}.")
        variaveis[str(nome)] = {"usar": decisao["usar"]}
    segredos: dict[str, dict[str, bool]] = {}
    for chave, decisao in (bruto.get("segredos") or {}).items():
        if not SEGREDO.match(str(chave)) or not isinstance(decisao, dict) or not isinstance(decisao.get("usar"), bool):
            raise RequisitosInvalidos(f"decisão do segredo {chave}: envie {{\"usar\": true|false}}.")
        segredos[str(chave)] = {"usar": decisao["usar"]}
    extras: list[dict[str, Any]] = []
    brutos = bruto.get("extras") or []
    if not isinstance(brutos, list) or len(brutos) > LIMITE_DE_EXTRAS:
        raise RequisitosInvalidos(f"extras: até {LIMITE_DE_EXTRAS} variáveis.")
    for extra in brutos:
        nome = str((extra or {}).get("nome") or "").strip() if isinstance(extra, dict) else ""
        if not NOME_DA_VARIAVEL.match(nome):
            raise RequisitosInvalidos("Variável acrescentada: use letras, números e sublinhado, sem começar por número.")
        if any(e["nome"] == nome for e in extras):
            raise RequisitosInvalidos(f"Variável {nome} repetida.")
        descricao = str(extra.get("descricao") or "").strip()[:300] or None
        extras.append({"nome": nome, "sensivel": bool(extra.get("sensivel", parece_sensivel(nome))), "descricao": descricao})
    return {"variaveis": variaveis, "segredos": segredos, "extras": extras}


def montar_plano(analise: dict[str, Any] | None, decisoes: dict[str, Any] | None, chave_da_automacao: str) -> Plano:
    """O plano a partir da análise da versão e das decisões da pessoa. Sem análise (versão de antes): só as extras."""
    decisoes = validar_decisoes(decisoes)
    proprio = segredo_proprio(chave_da_automacao)
    analise = analise if isinstance(analise, dict) and analise.get("formato") == FORMATO_DA_ANALISE else {}
    sensivel_do_campo: dict[tuple[str, str], bool] = {}
    variaveis: list[VariavelDoPlano] = []
    usados_por_campo: dict[str, str] = {}

    def campo_livre(nome: str) -> str:
        campo = campo_da_variavel(nome)
        base, n = campo, 2
        while usados_por_campo.get(campo, nome) != nome:
            campo = f"{base[:37]}_{n}"
            n += 1
        usados_por_campo[campo] = nome
        return campo

    for bruta in analise.get("variaveis") or []:
        if not isinstance(bruta, dict) or not NOME_DA_VARIAVEL.match(str(bruta.get("nome") or "")):
            continue
        nome = str(bruta["nome"])
        sensivel = bool(bruta.get("sensivel")) or parece_sensivel(nome)
        fornecida = bruta.get("fornecida_por") if isinstance(bruta.get("fornecida_por"), dict) else None
        na_execucao = bruta.get("na_execucao")
        if fornecida and SEGREDO.match(str(fornecida.get("segredo") or "")) and CAMPO.match(str(fornecida.get("campo") or "")):
            segredo, campo = str(fornecida["segredo"]), str(fornecida["campo"])
            sensivel_do_campo[(segredo, campo)] = sensivel_do_campo.get((segredo, campo), False) or sensivel
            padrao = True
        else:
            segredo, campo = proprio, campo_livre(nome)
            padrao = na_execucao is True or bruta.get("obrigatorio") is True or _declarada(bruta)
        obrigatorio = bruta.get("obrigatorio") is not False
        usar = decisoes["variaveis"].get(nome, {}).get("usar", padrao)
        variaveis.append(VariavelDoPlano(nome=nome, segredo=segredo, campo=campo, sensivel=sensivel,
                                         obrigatorio=obrigatorio and usar, usar=usar,
                                         descricao=_texto(bruta.get("descricao")), na_execucao=na_execucao))
    for extra in decisoes["extras"]:
        if any(v.nome == extra["nome"] for v in variaveis):
            continue
        usar = decisoes["variaveis"].get(extra["nome"], {}).get("usar", True)
        variaveis.append(VariavelDoPlano(nome=extra["nome"], segredo=proprio, campo=campo_livre(extra["nome"]),
                                         sensivel=extra["sensivel"], obrigatorio=usar, usar=usar,
                                         descricao=extra["descricao"], origem="pessoa", na_execucao=True))
    if len(variaveis) > LIMITE_DE_VARIAVEIS:
        raise RequisitosInvalidos(f"A automação usa mais de {LIMITE_DE_VARIAVEIS} variáveis de ambiente.")

    segredos: list[SegredoDoPlano] = []
    vistos: set[str] = set()
    for bruto in analise.get("segredos") or []:
        if not isinstance(bruto, dict) or not SEGREDO.match(str(bruto.get("chave") or "")) or bruto["chave"] in vistos:
            continue
        chave = str(bruto["chave"])
        vistos.add(chave)
        campos = [str(c) for c in bruto.get("campos") or [] if CAMPO.match(str(c))]
        campos += [v.campo for v in variaveis if v.segredo == chave and v.campo not in campos]
        usar = decisoes["segredos"].get(chave, {}).get("usar", True)
        segredos.append(SegredoDoPlano(
            chave=chave, nome=_nome_do_segredo(chave), proprio=False, declarado=bool(bruto.get("declarado")),
            campos=tuple((c, sensivel_do_campo.get((chave, c), parece_sensivel(c))) for c in campos),
            obrigatorio=usar and bruto.get("obrigatorio") is not False, usar=usar))
    # Variável que aponta para um segredo que a análise não listou (não deveria acontecer): o segredo entra também.
    for chave in dict.fromkeys(v.segredo for v in variaveis if v.segredo != proprio and v.segredo not in vistos):
        vistos.add(chave)
        campos = list(dict.fromkeys(v.campo for v in variaveis if v.segredo == chave))
        usar = decisoes["segredos"].get(chave, {}).get("usar", True)
        segredos.append(SegredoDoPlano(chave=chave, nome=_nome_do_segredo(chave), proprio=False, usar=usar,
                                       obrigatorio=usar, campos=tuple((c, sensivel_do_campo.get((chave, c), parece_sensivel(c)))
                                                                      for c in campos)))
    proprias = [v for v in variaveis if v.segredo == proprio and v.usar]
    if proprias:
        segredos.insert(0, SegredoDoPlano(chave=proprio, nome=f"Ambiente de {chave_da_automacao}", proprio=True,
                                          usar=True, obrigatorio=any(v.obrigatorio for v in proprias),
                                          campos=tuple((v.campo, v.sensivel) for v in proprias)))
    if len(segredos) > LIMITE_DE_SEGREDOS:
        raise RequisitosInvalidos(f"A automação usa mais de {LIMITE_DE_SEGREDOS} segredos.")
    # Variável de segredo que a pessoa desligou não vai ao processo.
    desligados = {s.chave for s in segredos if not s.usar}
    variaveis = [v if v.segredo not in desligados else replace(v, usar=False, obrigatorio=False) for v in variaveis]
    divergencias = tuple(d for d in analise.get("divergencias") or [] if isinstance(d, dict))
    return Plano(variaveis=tuple(variaveis), segredos=tuple(segredos), divergencias=divergencias)


def faltando(plano: Plano, situacoes: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """O que falta para executar: cada segredo obrigatório sem existir, desligado, vencido ou com campo sem valor
    (``situacoes``: ``Segredos.situacao``, já com o da máquina por cima). Variável opcional sem valor não conta."""
    saida: list[dict[str, Any]] = []
    obrigatorios = {v.segredo: set() for v in plano.em_uso()}
    for v in plano.em_uso():
        if v.obrigatorio:
            obrigatorios[v.segredo].add(v.campo)
    for segredo in plano.segredos:
        if not segredo.usar:
            continue
        situacao = situacoes.get(segredo.chave) or {}
        campos = set(obrigatorios.get(segredo.chave, set()))
        if segredo.obrigatorio and not segredo.proprio:
            campos |= {c for c, _ in segredo.campos}
        if not campos:
            continue
        com_valor = set(situacao.get("com_valor") or [])
        sem_valor = sorted(c for c in campos if c not in com_valor)
        if not situacao.get("existe"):
            motivo = "não existe"
        elif not situacao.get("ativo"):
            motivo = "está desativado"
        elif not situacao.get("ligado"):
            motivo = "não está ligado à automação"
        elif situacao.get("vencido"):
            motivo = "venceu ou foi revogado"
        elif sem_valor:
            motivo = "falta valor"
        else:
            continue
        variaveis = sorted(v.nome for v in plano.em_uso() if v.segredo == segredo.chave and v.campo in (sem_valor or campos))
        saida.append({"segredo": segredo.chave, "proprio": segredo.proprio, "motivo": motivo,
                      "campos": sem_valor or sorted(campos), "variaveis": variaveis})
    return saida


def descrever_faltando(itens: list[dict[str, Any]]) -> str:
    partes = []
    for item in itens:
        if item["proprio"]:
            partes.append(", ".join(item["variaveis"]) or item["segredo"])
        else:
            partes.append(f"segredo {item['segredo']} ({item['motivo']}: {', '.join(item['campos'])})")
    return "; ".join(partes)


def _declarada(bruta: dict[str, Any]) -> bool:
    return any(isinstance(o, dict) and o.get("tipo") == "manifesto" for o in bruta.get("origens") or [])


def _texto(valor: Any) -> str | None:
    texto = str(valor or "").strip()
    return texto[:300] or None


def _nome_do_segredo(chave: str) -> str:
    return chave.replace("_", " ").replace("-", " ").capitalize()
