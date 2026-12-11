"""O catálogo único dos códigos de erro (``contracts/errors/v1/catalogo.json``, Agent 0.5.0), sem banco.

Confere o formato de cada código e que todo código que o código-fonte do Agent manda está no catálogo ou numa das
listas que ele referencia (recusa de oferta, recusa da publicação, gateway): um código novo no Agent sem orientação
para a pessoa quebra este teste.
"""

from __future__ import annotations

import json
import re

from modules.shared.infrastructure.catalogo_de_erros import CATALOGO, catalogo, explicar
from modules.shared.infrastructure.contracts import CONTRACTS_ROOT

RAIZ = CONTRACTS_ROOT.parent
FONTES_DO_AGENT = RAIZ / "agent" / "src"

# Textos em maiúsculas no Agent que não são códigos de erro para pessoas, cada um com o motivo.
NAO_SAO_CODIGOS = {
    "VIRTUAL_ENV": "variável de ambiente que o Agent tira do processo",
    "PIP_CONFIG_FILE": "variável de ambiente que o Agent tira do processo",
    "NUMBER_OF_PROCESSORS": "variável do Windows lida no diagnóstico",
    "PROCESSOR_ARCHITECTURE": "variável do Windows lida no diagnóstico",
    "PROTOCOL_VERSION_UNSUPPORTED": "recebido do Portal no handshake, não mandado",
    "SEM_RESULTADO": "recusa de mensagem que só vai para o log da máquina",
    "RECUSADA": "recusa de mensagem que só vai para o log da máquina (o Portal não mandou código)",
    "UNKNOWN_ACTION": "resposta a comando (agent.command.ack), conferida pelo contrato do comando",
    "INVALID": "resposta a comando (agent.command.ack), conferida pelo contrato do comando",
    "EXPIRED": "resposta a comando (agent.command.ack), conferida pelo contrato do comando",
}
PREFIXOS_DE_VARIAVEL = ("PORTAL_", "AUTOMATION_")
CODIGOS_DA_PLATAFORMA_COM_PREFIXO = {"AUTOMATION_ERROR"}
LITERAL = re.compile(r'"([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)"')
# Código de uma palavra só ("TIMEOUT") não tem sublinhado: pega pelos pontos onde o Agent cria um erro.
NO_ERRO = re.compile(r'(?:\bErro|\bFalhar|FalhaDoPacote|FalhaAoLancar|FalhaDaAtualizacao|\bRecusar|\bRecusado|RecusaDaMensagem)'
                     r'\([^"\n]*?"([A-Z][A-Z0-9_]+)"')


def _ler(caminho):
    return json.loads(caminho.read_text(encoding="utf-8"))


def _conhecidos() -> set[str]:
    contrato = _ler(CATALOGO)
    referencias = {nome: (CATALOGO.parent / caminho).resolve() for nome, caminho in contrato["referencias"].items()}
    conhecidos = set(contrato["codigos"])
    for caminho in referencias.values():
        conhecidos |= set(_ler(caminho)["enum"])
    return conhecidos


def test_cada_codigo_tem_o_que_a_tela_mostra() -> None:
    contrato = _ler(CATALOGO)
    valores = contrato["valores"]
    assert contrato["formato"] == "biason-erros/1"
    for codigo, item in contrato["codigos"].items():
        assert re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", codigo), codigo
        assert set(item) == {"onde", "etapa", "titulo", "o_que_fazer", "quem_resolve", "tenta_de_novo"}, codigo
        assert item["onde"] and set(item["onde"]) <= set(valores["onde"]), codigo
        assert item["etapa"] is None or item["etapa"] in valores["etapa"], codigo
        assert item["quem_resolve"] in valores["quem_resolve"], codigo
        assert isinstance(item["tenta_de_novo"], bool), codigo
        assert 10 <= len(item["titulo"]) <= 120 and item["titulo"].endswith("."), codigo
        assert 10 <= len(item["o_que_fazer"]) <= 400 and item["o_que_fazer"].endswith("."), codigo


def test_todo_codigo_que_o_agent_manda_esta_catalogado() -> None:
    conhecidos = _conhecidos()
    faltando: dict[str, list[str]] = {}
    arquivos = [p for p in FONTES_DO_AGENT.rglob("*.cs") if not {"bin", "obj"} & set(p.parts)]
    assert len(arquivos) > 50
    for arquivo in arquivos:
        for numero, linha in enumerate(arquivo.read_text(encoding="utf-8-sig").splitlines(), start=1):
            for codigo in set(LITERAL.findall(linha)) | set(NO_ERRO.findall(linha)):
                if codigo in conhecidos or codigo in NAO_SAO_CODIGOS:
                    continue
                if codigo.startswith(PREFIXOS_DE_VARIAVEL) and codigo not in CODIGOS_DA_PLATAFORMA_COM_PREFIXO:
                    continue
                faltando.setdefault(codigo, []).append(f"{arquivo.relative_to(RAIZ).as_posix()}:{numero}")
    assert not faltando, f"códigos do Agent fora de contracts/errors/v1/catalogo.json: {faltando}"


def test_o_catalogo_nao_contradiz_as_listas_referenciadas() -> None:
    # O catálogo pode orientar um código de recusa de oferta (o que fazer), mas não inventar códigos de outras listas.
    publicacao = set(_ler(CONTRACTS_ROOT / "release" / "v1" / "codigos-de-recusa.json")["enum"])
    gateway = set(_ler(CONTRACTS_ROOT / "errors" / "portal-error-codes.json")["enum"])
    assert not (set(catalogo()) & (publicacao | gateway))


def test_explicar_usa_o_catalogo_e_cai_na_recusa_de_oferta() -> None:
    assert explicar("READINESS_FAILED") == {
        "codigo": "READINESS_FAILED", "titulo": catalogo()["READINESS_FAILED"]["titulo"],
        "o_que_fazer": catalogo()["READINESS_FAILED"]["o_que_fazer"], "quem_resolve": "ti", "tenta_de_novo": False}
    recusa = explicar("INSUFFICIENT_MEMORY")
    assert recusa is not None and recusa["titulo"] and recusa["o_que_fazer"] is None
    assert explicar("NAO_EXISTE_ESSE") is None and explicar(None) is None and explicar("") is None
