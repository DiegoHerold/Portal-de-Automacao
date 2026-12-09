"""Lote padrão (``a.rodar_lote``), tipos de erro, ``tentar``, ``dormir``, parâmetros do job e log do Python."""

from __future__ import annotations

import io
import json
import logging
import time
from pathlib import Path
from typing import Any

import pytest
from test_sdk import TransporteMemoria

from portal_automacoes import (Automacao, ErroDeNegocio, ErroDoLote, ErroFatal, ErroTemporario, Item, ItemIgnorado,
                               ParadaSolicitada)
from portal_automacoes.fila import FilaLocal
from portal_automacoes.lote import ordenar

PARAR = {"protocol_version": "automation-events/1", "command_id": "cmd_1", "type": "parar_apos_item",
         "issued_at": "2026-12-09T14:00:00Z"}
CANCELAR = {**PARAR, "command_id": "cmd_2", "type": "cancelar"}


@pytest.fixture
def transporte() -> TransporteMemoria:
    return TransporteMemoria()


def nova(transporte: TransporteMemoria, tmp_path: Path, job: dict[str, Any] | None = None) -> Automacao:
    ambiente: dict[str, str] = {}
    if job is not None:
        arquivo = tmp_path / "job.json"
        arquivo.write_text(json.dumps(job), encoding="utf-8")
        ambiente["PORTAL_JOB_ARQUIVO"] = str(arquivo)
    return Automacao(transporte, FilaLocal(tmp_path / "fila.db"), "teste-1.0", log_local=io.StringIO(),
                     ambiente=ambiente, interromper=lambda: None)


def itens_concluidos(transporte: TransporteMemoria) -> dict[str, tuple[str, str | None]]:
    return {e["payload"]["item"]: (e["payload"]["situacao"], e["payload"].get("resumo"))
            for e in transporte.recebidos if e["type"] == "item.concluido"}


def fim(transporte: TransporteMemoria) -> dict[str, Any]:
    return next(e["payload"] for e in transporte.recebidos if e["type"] == "execucao.concluida")


def test_itens_e_parametros_vem_do_job(transporte: TransporteMemoria, tmp_path: Path) -> None:
    job = {"parametros": {"competencia": "11/2026"},
           "itens": [{"chave": "1", "rotulo": "Matriz", "grupo": "1", "atributos": {"email": "x@y"}}]}
    a = nova(transporte, tmp_path, job)
    assert a.parametros == {"competencia": "11/2026"}
    assert a.itens[0]["rotulo"] == "Matriz"
    fora = tmp_path / "fora"
    fora.mkdir()
    assert nova(transporte, fora).parametros == {} and nova(transporte, fora).itens == []  # fora de um job: vazio


def test_lote_completo_ordena_o_grupo_e_decide_pelo_tipo_do_erro(transporte: TransporteMemoria, tmp_path: Path) -> None:
    job = {"parametros": {}, "itens": [
        {"chave": "20", "rotulo": "Filial A", "grupo": "10"},
        {"chave": "30", "rotulo": "Sozinha"},
        {"chave": "10", "rotulo": "Matriz", "grupo": "10"},
        {"chave": "40", "rotulo": "Inativa"},
        {"chave": "50", "rotulo": "Sem rubrica"},
        {"chave": "60", "rotulo": "Quebra"},
    ]}
    vistos: list[str] = []
    finalizado: list[str] = []

    def processar(item: Item) -> None:
        vistos.append(item.chave)
        if item.chave == "40":
            raise ItemIgnorado("empresa inativa")
        if item.chave == "50":
            raise ErroDeNegocio("rubrica 123 sem parametrização")
        if item.chave == "60":
            {}["nao_tem"]

    with nova(transporte, tmp_path, job) as a:
        resultado = a.rodar_lote(processar, finalizar=lambda r: finalizado.append(r.resumo()))

    assert vistos == ["10", "20", "30", "40", "50", "60"]  # a matriz antes da filial, o grupo junto
    situacoes = itens_concluidos(transporte)
    assert situacoes["10"] == ("ok", None) and situacoes["40"] == ("ignorado", "empresa inativa")
    assert situacoes["50"] == ("erro", "rubrica 123 sem parametrização")
    assert resultado.resumo() == "3 ok, 2 com erro, 1 ignorado(s)" == finalizado[0]
    assert fim(transporte) == {"situacao": "atencao", "resumo": "3 ok, 2 com erro, 1 ignorado(s)"}
    logs = [e["payload"]["texto"] for e in transporte.recebidos if e["type"] == "log"]
    assert "Sem rubrica: rubrica 123 sem parametrização" in logs  # erro de negócio: só a mensagem
    inesperado = next(t for t in logs if t.startswith("Quebra"))
    assert "KeyError" in inesperado and "test_lote.py" in inesperado  # inesperado: onde no código
    progresso = [(e["payload"]["atual"], e["payload"]["total"]) for e in transporte.recebidos if e["type"] == "progresso"]
    assert progresso[0] == (0, 6) and progresso[-1] == (6, 6)


def test_erro_fatal_para_o_lote_e_a_execucao_termina_com_erro(transporte: TransporteMemoria, tmp_path: Path) -> None:
    vistos: list[str] = []
    finalizado: list[Any] = []

    def processar(item: Item) -> None:
        vistos.append(item.chave)
        if item.chave == "b":
            raise ErroFatal("o programa não abriu")

    with pytest.raises(ErroFatal):
        with nova(transporte, tmp_path) as a:
            a.rodar_lote(processar, ["a", "b", "c"], finalizar=finalizado.append)
    assert vistos == ["a", "b"]
    assert finalizado[0].fatal == "o programa não abriu" and finalizado[0].resumo() == "1 ok, 1 com erro, 1 não feito(s)"
    assert fim(transporte)["situacao"] == "erro"
    assert any(e["payload"].get("nivel") == "critico" for e in transporte.recebidos if e["type"] == "log")


def test_nenhum_item_deu_certo_e_erro_da_execucao(transporte: TransporteMemoria, tmp_path: Path) -> None:
    def processar(item: Item) -> None:
        raise ErroDeNegocio("sem dado")

    with pytest.raises(ErroDoLote):
        with nova(transporte, tmp_path) as a:
            a.rodar_lote(processar, ["a", "b"])
    assert fim(transporte)["situacao"] == "erro" and "nenhum item deu certo" in fim(transporte)["resumo"]


def test_grupo_que_depende_do_primeiro_ignora_as_filiais(transporte: TransporteMemoria, tmp_path: Path) -> None:
    itens = [{"chave": "10", "grupo": "10"}, {"chave": "11", "grupo": "10"}, {"chave": "20"}]

    def processar(item: Item) -> None:
        if item.chave == "10":
            raise ErroDeNegocio("matriz sem rubricas")

    with nova(transporte, tmp_path) as a:
        a.rodar_lote(processar, itens, grupo_depende_do_primeiro=True)
    situacoes = itens_concluidos(transporte)
    assert situacoes["11"] == ("ignorado", "o primeiro do grupo (10) deu erro") and situacoes["20"][0] == "ok"


def test_parar_depois_do_item_termina_o_atual_e_nao_comeca_outro(transporte: TransporteMemoria, tmp_path: Path) -> None:
    vistos: list[str] = []
    finalizado: list[Any] = []

    def processar(item: Item) -> None:
        vistos.append(item.chave)
        transporte.comandos_pendentes.append(PARAR)

    with pytest.raises(ParadaSolicitada):
        with nova(transporte, tmp_path) as a:
            a.rodar_lote(processar, ["a", "b"], finalizar=finalizado.append)
    assert vistos == ["a"] and itens_concluidos(transporte) == {"a": ("ok", None)}
    assert finalizado[0].parado and fim(transporte)["situacao"] == "interrompida"


def test_item_com_atencao_conta_como_atencao(transporte: TransporteMemoria, tmp_path: Path) -> None:
    with nova(transporte, tmp_path) as a:
        resultado = a.rodar_lote(lambda item: a.atencao("rubricas a parametrizar"), ["a"])
    assert resultado.atencao == ["a"] and itens_concluidos(transporte)["a"][0] == "atencao"
    assert fim(transporte)["situacao"] == "atencao"


def test_retomada_diz_as_etapas_ja_feitas() -> None:
    item = Item.de({"chave": "5", "retomada": {"execucao_anterior": "e1", "situacao_anterior": "cancelado",
                                              "etapas_concluidas": ["rubricas"]}})
    assert item.e_continuacao and item.ja_feita("rubricas") and not item.ja_feita("txt")
    assert not Item.de("7").e_continuacao and Item.de(7).chave == "7"


def test_ordenar_mantem_a_ordem_de_quem_nao_tem_grupo() -> None:
    itens = [Item.de(d) for d in ({"chave": "b"}, {"chave": "x", "grupo": "m"}, {"chave": "a"}, {"chave": "m", "grupo": "m"})]
    assert [i.chave for i in ordenar(itens)] == ["b", "m", "x", "a"]


def test_tentar_repete_so_o_erro_temporario(transporte: TransporteMemoria, tmp_path: Path) -> None:
    a = nova(transporte, tmp_path)
    tentativas: list[int] = []

    def instavel() -> str:
        tentativas.append(1)
        if len(tentativas) < 3:
            raise ErroTemporario("tela demorou")
        return "pronto"

    assert a.tentar(instavel, vezes=3, espera_s=0.01) == "pronto" and len(tentativas) == 3
    avisos = [e["payload"]["texto"] for e in transporte.recebidos if e["type"] == "log"]
    assert len(avisos) == 2 and "tentativa 1 de 3" in avisos[0]
    with pytest.raises(ErroTemporario):
        a.tentar(lambda: (_ for _ in ()).throw(ErroTemporario("sempre")), vezes=2, espera_s=0.01)
    with pytest.raises(ValueError):  # outro erro não é repetido
        a.tentar(lambda: int("x"), vezes=5, espera_s=10)


def test_dormir_atende_o_cancelamento(transporte: TransporteMemoria, tmp_path: Path) -> None:
    a = nova(transporte, tmp_path)
    transporte.comandos_pendentes.append(CANCELAR)
    inicio = time.monotonic()
    with pytest.raises(ParadaSolicitada):
        a.dormir(30)
    assert time.monotonic() - inicio < 5
    a.fechar()


def test_handler_de_log_manda_o_logging_para_o_portal(transporte: TransporteMemoria, tmp_path: Path) -> None:
    a = nova(transporte, tmp_path)
    registro = logging.getLogger("minha_automacao.teste")
    registro.setLevel(logging.DEBUG)
    handler = a.handler_de_log()
    registro.addHandler(handler)
    try:
        registro.debug("não vai (abaixo do nível)")
        registro.info("abrindo o programa")
        registro.warning("tela lenta")
        logging.getLogger("portal_automacoes.x").addHandler(handler)
        logging.getLogger("portal_automacoes.x").warning("do próprio SDK: não volta")
    finally:
        registro.removeHandler(handler)
        logging.getLogger("portal_automacoes.x").removeHandler(handler)
    logs = [(e["payload"]["nivel"], e["payload"]["texto"]) for e in transporte.recebidos if e["type"] == "log"]
    assert logs == [("info", "abrindo o programa"), ("aviso", "tela lenta")]
    a.fechar()
