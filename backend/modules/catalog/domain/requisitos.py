"""Requisitos da automação: as variáveis de ambiente e os segredos que ela usa (Agent 0.5.0, 10/12/2026).

A análise (``portal_automacoes.requisitos``, formato ``biason-requisitos/1``) sai do pacote quando ele é preparado
para publicar e fica na versão. Daqui sai o **plano do ambiente**: cada variável que o Agent põe no processo da
automação (nos testes de prontidão e nas execuções) e de onde vem o valor, sempre um campo de um segredo do cofre:

- variável que a automação lê de um segredo dela (``fornecida_por``): o campo daquele segredo (ex.: ``dominio.senha``
  vira ``DOMINIO_DB_PASSWORD``);
- as outras: o campo ``<variavel em minúsculas>`` do segredo próprio da automação, ``ambiente.<chave>``; a variável
  sensível vira campo oculto.

A pessoa não digita nomes: só os valores e, se quiser, "não usar" numa variável ou segredo opcional. Contrato 1.3
(ADR-071): a variável declarada em ``ambiente`` traz tipo, padrão, validação e escopo; a pessoa escolhe a fonte de
cada uma (``fonte``): digitar (``valor``, no segredo próprio), um campo de um segredo que já existe ou de um novo
(``segredo``, sem duplicar), o padrão declarado (``padrao``) ou o valor de cada máquina (escopo ``maquina``). Variável
declarada obrigatória não pode ser desligada. A marca do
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
TIPOS_DE_VALOR = ("texto", "inteiro", "numero", "sim_nao", "email", "url", "caminho", "lista", "json")
FONTES = ("valor", "segredo", "padrao")
_EMAIL = re.compile(r"^[^@\s;,]+@[^@\s;,]+\.[^@\s;,]+$")
_URL = re.compile(r"^(https?|wss?|ftp)://[^\s]+$", re.IGNORECASE)
_SIM_NAO = {"true", "false", "1", "0", "sim", "nao", "não", "yes", "no"}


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
    tipo: str = "texto"
    padrao: str | None = None
    validacao: dict[str, Any] | None = None
    escopo: str = "geral"  # ou "maquina": cada máquina precisa do seu valor
    declarada: bool = False  # no ambiente: do automation.yaml (1.3)
    fonte: str = "valor"  # valor | segredo | padrao
    # A automação pede este valor num segredo dela (``fornecida_por``, ex.: ``gob.senha``) e a pessoa escolheu outra
    # fonte (22/12/2026, ADR-093): o pedido daquele campo, na execução, é respondido com a fonte escolhida.
    substitui: tuple[str, str] | None = None

    def como_dict(self) -> dict[str, Any]:
        return {"nome": self.nome, "segredo": self.segredo, "campo": self.campo, "sensivel": self.sensivel,
                "obrigatorio": self.obrigatorio, "usar": self.usar, "descricao": self.descricao, "origem": self.origem,
                "na_execucao": self.na_execucao, "tipo": self.tipo, "padrao": self.padrao, "validacao": self.validacao,
                "escopo": self.escopo, "declarada": self.declarada, "fonte": self.fonte,
                "substitui": {"segredo": self.substitui[0], "campo": self.substitui[1]} if self.substitui else None}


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
        return [v for v in self.variaveis if v.usar and (v.segredo in usados or v.fonte == "padrao")]

    def da_maquina(self) -> list[VariavelDoPlano]:
        """Variáveis de escopo ``maquina`` em uso: cada máquina precisa do seu valor (o geral não serve)."""
        return [v for v in self.em_uso() if v.escopo == "maquina" and v.fonte != "padrao"]

    def campos_por_segredo(self) -> dict[str, list[str]]:
        """Os campos que o plano espera de cada segredo em uso (o que a situação e o Agent conferem)."""
        saida: dict[str, list[str]] = {}
        for segredo in self.segredos:
            if segredo.usar:
                saida[segredo.chave] = [c for c, _ in segredo.campos]
        return saida

    def substituicoes(self) -> dict[str, dict[str, tuple[str, str]]]:
        """Para o pedido de segredo na execução: ``{segredo pedido: {campo: (segredo de onde vem, campo)}}``. Só as
        variáveis em uso cuja fonte a pessoa trocou (valor digitado ou outro segredo; o padrão não é segredo; o valor
        por máquina segue só pelas variáveis de ambiente)."""
        saida: dict[str, dict[str, tuple[str, str]]] = {}
        for v in self.em_uso():
            if v.substitui and v.fonte != "padrao" and v.escopo != "maquina" and (v.segredo, v.campo) != v.substitui:
                saida.setdefault(v.substitui[0], {})[v.substitui[1]] = (v.segredo, v.campo)
        return saida

    def para_o_agent(self, versoes: dict[str, int | None]) -> dict[str, Any] | None:
        """O item ``ambiente`` do estado desejado: nomes, de onde vem cada um e a marca. Nunca valores."""
        variaveis = [{"nome": v.nome, "segredo": v.segredo, "campo": v.campo, "obrigatorio": v.obrigatorio}
                     for v in self.em_uso()]
        if not variaveis:
            return None
        return {"marca": marca(self.para_a_marca(), versoes), "variaveis": variaveis}

    def para_a_marca(self) -> list[dict[str, Any]]:
        """O que entra na marca: o plano em uso e, quando muda o que o processo recebe sem mudar segredo, o padrão
        entregue e o escopo por máquina (a fonte trocada refaz os testes de prontidão)."""
        saida = []
        for v in self.em_uso():
            item: dict[str, Any] = {"nome": v.nome, "segredo": v.segredo, "campo": v.campo, "obrigatorio": v.obrigatorio}
            if v.padrao is not None:
                item["padrao"] = v.padrao
                item["fonte"] = v.fonte
            if v.escopo == "maquina":
                item["escopo"] = v.escopo
            saida.append(item)
        return saida


def marca(variaveis: list[dict[str, Any]], versoes: dict[str, int | None]) -> str:
    """SHA-256 do JSON canônico do plano em uso e das versões dos segredos (a do geral e a da máquina, se houver)."""
    texto = json.dumps({"variaveis": variaveis, "versoes": dict(sorted(versoes.items()))}, sort_keys=True,
                       ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def validar_decisoes(bruto: Any) -> dict[str, Any]:
    """``{"variaveis": {NOME: {"usar": bool, "fonte"?: {"tipo": "valor"|"padrao"} | {"tipo": "segredo", "segredo",
    "campo"}}}, "segredos": {chave: {"usar": bool}}, "extras": [{"nome", "sensivel", "obrigatorio", "descricao"}]}``: o
    que a pessoa decidiu sobre a análise. Tudo opcional."""
    if bruto is None:
        return {"variaveis": {}, "segredos": {}, "extras": []}
    if not isinstance(bruto, dict):
        raise RequisitosInvalidos("decisoes: envie um objeto.")
    variaveis: dict[str, dict[str, Any]] = {}
    for nome, decisao in (bruto.get("variaveis") or {}).items():
        if not NOME_DA_VARIAVEL.match(str(nome)) or not isinstance(decisao, dict) or not isinstance(decisao.get("usar"), bool):
            raise RequisitosInvalidos(f"decisão da variável {nome}: envie {{\"usar\": true|false}}.")
        variaveis[str(nome)] = {"usar": decisao["usar"]}
        fonte = decisao.get("fonte")
        if fonte is not None:
            if not isinstance(fonte, dict) or fonte.get("tipo") not in FONTES:
                raise RequisitosInvalidos(f"{nome}: a fonte é valor, segredo ou padrao.")
            if fonte["tipo"] == "segredo":
                segredo, campo = str(fonte.get("segredo") or ""), str(fonte.get("campo") or "")
                if not SEGREDO.match(segredo) or segredo.startswith(PREFIXO_DO_PROPRIO) or not CAMPO.match(campo):
                    raise RequisitosInvalidos(f"{nome}: escolha o segredo (chave em minúsculas) e o campo dele.")
                variaveis[str(nome)]["fonte"] = {"tipo": "segredo", "segredo": segredo, "campo": campo}
            else:
                variaveis[str(nome)]["fonte"] = {"tipo": fonte["tipo"]}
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
        extras.append({"nome": nome, "sensivel": bool(extra.get("sensivel", parece_sensivel(nome))),
                       "obrigatorio": extra.get("obrigatorio") is not False, "descricao": descricao})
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
        declarada = bruta.get("declarada") is True or _declarada(bruta)
        sensivel = bool(bruta.get("sensivel")) or (parece_sensivel(nome) and bruta.get("sensivel") is not False
                                                    if not declarada else bool(bruta.get("sensivel")))
        fornecida = bruta.get("fornecida_por") if isinstance(bruta.get("fornecida_por"), dict) else None
        na_execucao = bruta.get("na_execucao")
        decisao = decisoes["variaveis"].get(nome, {})
        escolhida = decisao.get("fonte") or {}
        valida = (fornecida if fornecida and SEGREDO.match(str(fornecida.get("segredo") or ""))
                  and CAMPO.match(str(fornecida.get("campo") or "")) else None)
        pedida = (str(valida["segredo"]), str(valida["campo"])) if valida else None
        tipo = bruta.get("tipo") if bruta.get("tipo") in TIPOS_DE_VALOR else "texto"
        padrao_declarado = None if sensivel or bruta.get("padrao") is None else _como_texto(bruta.get("padrao"))
        escopo = "maquina" if bruta.get("escopo") == "maquina" else "geral"
        if escolhida.get("tipo") == "segredo":
            segredo, campo, fonte = escolhida["segredo"], escolhida["campo"], "segredo"
            sensivel_do_campo[(segredo, campo)] = sensivel_do_campo.get((segredo, campo), False) or sensivel
            padrao = True
        elif pedida and escolhida.get("tipo") not in ("valor", "padrao"):
            segredo, campo, fonte = pedida[0], pedida[1], "segredo"
            sensivel_do_campo[(segredo, campo)] = sensivel_do_campo.get((segredo, campo), False) or sensivel
            padrao = True
        else:
            segredo, campo = proprio, campo_livre(nome)
            fonte = "padrao" if escolhida.get("tipo") == "padrao" and padrao_declarado is not None else "valor"
            padrao = na_execucao is True or bruta.get("obrigatorio") is True or declarada
        obrigatorio = bruta.get("obrigatorio") is not False
        usar = decisao.get("usar", padrao)
        if declarada and obrigatorio and not usar:
            raise RequisitosInvalidos(f"{nome} é obrigatória no automation.yaml: não dá para deixar de usar. Escolha de "
                                      "onde vem o valor (digitado, um segredo, o padrão ou por máquina).")
        variaveis.append(VariavelDoPlano(nome=nome, segredo=segredo, campo=campo, sensivel=sensivel,
                                         obrigatorio=obrigatorio and usar, usar=usar,
                                         descricao=_texto(bruta.get("descricao")), na_execucao=na_execucao,
                                         tipo=tipo, padrao=padrao_declarado,
                                         validacao=bruta.get("validacao") if isinstance(bruta.get("validacao"), dict) else None,
                                         escopo=escopo, declarada=declarada, fonte=fonte,
                                         substitui=pedida if pedida and (segredo, campo) != pedida else None))
    for extra in decisoes["extras"]:
        if any(v.nome == extra["nome"] for v in variaveis):
            continue
        usar = decisoes["variaveis"].get(extra["nome"], {}).get("usar", True)
        variaveis.append(VariavelDoPlano(nome=extra["nome"], segredo=proprio, campo=campo_livre(extra["nome"]),
                                         sensivel=extra["sensivel"], obrigatorio=usar and extra["obrigatorio"], usar=usar,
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
    # Variável com a fonte "padrão" não guarda valor: o Portal entrega o padrão declarado.
    proprias = [v for v in variaveis if v.segredo == proprio and v.usar and v.fonte != "padrao"]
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


def faltando(plano: Plano, situacoes: dict[str, dict[str, Any]],
             da_maquina: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """O que falta para executar: cada segredo obrigatório sem existir, desligado, vencido ou com campo sem valor
    (``situacoes``: ``Segredos.situacao``, já com o da máquina por cima). Variável opcional sem valor não conta, nem a
    que tem padrão declarado (o Portal entrega o padrão). Variável de escopo ``maquina``: só o segredo da máquina
    (``da_maquina``) conta; sem máquina (a visão geral), ela fica para a conferência de cada máquina."""
    saida: list[dict[str, Any]] = []
    obrigatorios: dict[str, set[str]] = {v.segredo: set() for v in plano.em_uso()}
    por_maquina = {(v.segredo, v.campo) for v in plano.da_maquina()}
    for v in plano.em_uso():
        if not v.obrigatorio or v.padrao is not None or v.fonte == "padrao":
            continue
        if (v.segredo, v.campo) in por_maquina:
            if da_maquina is None:
                continue
            situacao = da_maquina.get(v.segredo) or {}
            if not (situacao.get("existe") and situacao.get("ligado") and situacao.get("ativo")
                    and not situacao.get("vencido") and v.campo in (situacao.get("com_valor") or [])):
                saida.append({"segredo": v.segredo, "proprio": v.segredo.startswith(PREFIXO_DO_PROPRIO),
                              "motivo": "falta o valor desta máquina", "campos": [v.campo], "variaveis": [v.nome],
                              "por_maquina": True})
            continue
        obrigatorios[v.segredo].add(v.campo)
    for segredo in plano.segredos:
        if not segredo.usar:
            continue
        situacao = situacoes.get(segredo.chave) or {}
        campos = set(obrigatorios.get(segredo.chave, set()))
        if segredo.obrigatorio and not segredo.proprio:
            dispensados = {v.campo for v in plano.em_uso() if v.segredo == segredo.chave
                           and (v.padrao is not None or (v.segredo, v.campo) in por_maquina)}
            # O campo que a pessoa trocou por outra fonte não precisa estar neste segredo.
            dispensados |= {c for s, c in (v.substitui for v in plano.em_uso() if v.substitui) if s == segredo.chave}
            campos |= {c for c, _ in segredo.campos if c not in dispensados}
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


def _como_texto(valor: Any) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor)


def validar_valor(variavel: VariavelDoPlano, valor: str) -> str | None:
    """``None`` se o valor serve para a variável (tipo e validação do automation.yaml); senão, o motivo."""
    texto = valor.strip()
    regras = variavel.validacao or {}
    if variavel.tipo == "inteiro" and not re.fullmatch(r"[+-]?\d+", texto):
        return f"{variavel.nome}: informe um número inteiro."
    if variavel.tipo in ("inteiro", "numero"):
        try:
            numero = float(texto.replace(",", ".")) if variavel.tipo == "numero" else int(texto)
        except ValueError:
            return f"{variavel.nome}: informe um número."
        if isinstance(regras.get("minimo"), (int, float)) and numero < regras["minimo"]:
            return f"{variavel.nome}: no mínimo {regras['minimo']}."
        if isinstance(regras.get("maximo"), (int, float)) and numero > regras["maximo"]:
            return f"{variavel.nome}: no máximo {regras['maximo']}."
    if variavel.tipo == "sim_nao" and texto.lower() not in _SIM_NAO:
        return f"{variavel.nome}: use true ou false."
    if variavel.tipo == "email" and not all(_EMAIL.match(p.strip()) for p in re.split(r"[;,]", texto) if p.strip()):
        return f"{variavel.nome}: informe um e-mail válido (vários separados por ;)."
    if variavel.tipo == "url" and not _URL.match(texto):
        return f"{variavel.nome}: informe um endereço começando com http:// ou https://."
    if variavel.tipo == "json":
        try:
            json.loads(texto)
        except ValueError:
            return f"{variavel.nome}: informe um JSON válido."
    if isinstance(regras.get("tamanho_maximo"), int) and len(valor) > regras["tamanho_maximo"]:
        return f"{variavel.nome}: no máximo {regras['tamanho_maximo']} caracteres."
    if isinstance(regras.get("opcoes"), list) and regras["opcoes"] and texto not in [str(o) for o in regras["opcoes"]]:
        return f"{variavel.nome}: use uma destas opções: {', '.join(str(o) for o in regras['opcoes'])}."
    expressao = regras.get("expressao")
    if isinstance(expressao, str) and expressao and "(?" not in expressao and len(expressao) <= 200:
        try:
            if not re.fullmatch(expressao, valor):
                return f"{variavel.nome}: o valor não segue o formato esperado."
        except re.error:
            return None
    return None


def _declarada(bruta: dict[str, Any]) -> bool:
    return any(isinstance(o, dict) and o.get("tipo") == "manifesto" for o in bruta.get("origens") or [])


def _texto(valor: Any) -> str | None:
    texto = str(valor or "").strip()
    return texto[:300] or None


def _nome_do_segredo(chave: str) -> str:
    return chave.replace("_", " ").replace("-", " ").capitalize()


# -- arquivo .env (importar na aba Requisitos e no assistente de publicação) -------------------------------------------

LIMITE_DO_ENV = 64 * 1024
_LINHA_DO_ENV = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def ler_env(texto: Any) -> tuple[list[tuple[str, str]], list[str]]:
    """``(pares, problemas)`` de um texto no formato ``.env``: ``NOME=valor``, ``export NOME=valor``, aspas simples
    (literal) ou duplas (com ``\\n``, ``\\t``, ``\\"``), comentário com ``#`` no começo ou depois de espaço num valor
    sem aspas. Repetida: vale a última, como no python-dotenv. Os problemas citam a linha, nunca o valor."""
    if not isinstance(texto, str):
        raise RequisitosInvalidos("Envie o conteúdo do .env em texto.")
    if len(texto.encode("utf-8")) > LIMITE_DO_ENV:
        raise RequisitosInvalidos(f"O .env passa de {LIMITE_DO_ENV // 1024} KB: confira se é o arquivo certo.")
    pares: dict[str, str] = {}
    problemas: list[str] = []
    for numero, linha in enumerate(texto.lstrip("\ufeff").splitlines(), start=1):
        if not linha.strip() or linha.lstrip().startswith("#"):
            continue
        achado = _LINHA_DO_ENV.match(linha)
        if achado is None:
            problemas.append(f"linha {numero}: não está no formato NOME=valor")
            continue
        nome, bruto = achado.group(1), achado.group(2).strip()
        if bruto[:1] in ("'", '"'):
            aspas = bruto[0]
            fim = bruto.find(aspas, 1)
            while aspas == '"' and fim > 0 and bruto[fim - 1] == "\\":
                fim = bruto.find(aspas, fim + 1)
            if fim < 0:
                problemas.append(f"linha {numero}: {nome} abre aspas e não fecha (valor em várias linhas não é aceito)")
                continue
            valor = bruto[1:fim]
            if aspas == '"':
                valor = re.sub(r"\\(.)", lambda m: _ESCAPES.get(m.group(1), "\\" + m.group(1)), valor)
        else:
            valor = re.split(r"\s+#", bruto, maxsplit=1)[0].strip()
        if not NOME_DA_VARIAVEL.match(nome):
            problemas.append(f"linha {numero}: o nome {nome[:40]} não serve para variável de ambiente")
            continue
        pares.pop(nome, None)
        pares[nome] = valor
    return list(pares.items()), problemas


def novidades(atual: Plano, anterior: Plano | None) -> list[dict[str, str]]:
    """O que a versão mais nova pede de diferente da anterior: variável nova, que ficou obrigatória ou sensível, ou que
    mudou de segredo. O resto continua com o que já está configurado."""
    if anterior is None:
        return []
    antes = {v.nome: v for v in anterior.variaveis if v.origem != "pessoa"}
    saida: list[dict[str, str]] = []
    for v in atual.variaveis:
        if v.origem == "pessoa":
            continue
        velha = antes.get(v.nome)
        if velha is None:
            saida.append({"nome": v.nome, "motivo": "nova"})
        elif v.obrigatorio and not velha.obrigatorio:
            saida.append({"nome": v.nome, "motivo": "agora obrigatória"})
        elif (v.segredo, v.campo) != (velha.segredo, velha.campo):
            saida.append({"nome": v.nome, "motivo": "vem de outro segredo"})
        elif v.sensivel and not velha.sensivel:
            saida.append({"nome": v.nome, "motivo": "agora sensível"})
    return saida

