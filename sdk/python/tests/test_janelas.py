"""Várias janelas ao mesmo tempo (0.16.0): cada uma com o seu item, prints e logs; um lote só."""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

import pytest
from test_lote import CANCELAR, PARAR, fim, itens_concluidos, nova
from test_sdk import TransporteMemoria

from portal_automacoes import ErroDeNegocio, ErroFatal, ErroTemporario, JanelaPerdida, ParadaSolicitada


@pytest.fixture
def transporte() -> TransporteMemoria:
    return TransporteMemoria()


@pytest.fixture(scope="module")
def print_da_tela() -> bytes:
    import io

    from PIL import Image

    saida = io.BytesIO()
    Image.effect_noise((200, 120), 60).convert("RGB").save(saida, "PNG")
    return saida.getvalue()


def job(n: int) -> dict[str, Any]:
    return {"itens": [{"chave": str(i), "rotulo": f"Empresa {i}"} for i in range(1, n + 1)]}


def test_cada_print_log_e_etapa_sai_com_a_empresa_da_sua_janela(transporte: TransporteMemoria, tmp_path: Path,
                                                                  print_da_tela: bytes) -> None:
    juntas = threading.Barrier(3, timeout=10)  # as três janelas estão mesmo no meio do trabalho ao mesmo tempo

    def processar(item: Any) -> None:
        with a.etapa("consulta"):
            juntas.wait()
            a.log(f"log de {item.chave}")
            a.passo(f"print de {item.chave}", imagem=print_da_tela)
            juntas.wait()
            a.resumo(f"resumo de {item.chave}")
            if item.chave == "2":
                a.atencao("atenção de 2")
            juntas.wait()

    with nova(transporte, tmp_path, job(6)) as a:
        resultado = a.rodar_lote(processar, janelas=3)

    assert sorted(resultado.ok + resultado.atencao) == ["1", "2", "3", "4", "5", "6"] and resultado.atencao == ["2"]
    for e in transporte.recebidos:
        corpo = e["payload"]
        if e["type"] == "passo":
            assert corpo["rotulo"] == f"print de {corpo['item']}" and corpo["imagem_id"]
        if e["type"] == "log":
            assert corpo["texto"] == f"log de {corpo['item']}"
    passos = [e["payload"] for e in transporte.recebidos if e["type"] == "passo"]
    assert len({p["imagem_id"] for p in passos}) == 6 and {p["item"] for p in passos} == set("123456")
    for tipo in ("etapa.iniciada", "etapa.concluida"):
        assert sorted(e["payload"]["item"] for e in transporte.recebidos if e["type"] == tipo) == list("123456")
    assert itens_concluidos(transporte) == {
        **{c: ("ok", f"resumo de {c}") for c in "13456"}, "2": ("atencao", "resumo de 2")}
    sequencias = [e["sequence"] for e in transporte.recebidos]
    assert sequencias == sorted(set(sequencias))
    progresso = [e["payload"]["atual"] for e in transporte.recebidos if e["type"] == "progresso"]
    assert progresso == [0, 1, 2, 3, 4, 5, 6]


def test_abre_uma_por_vez_so_depois_da_primeira_e_cada_janela_fecha(transporte: TransporteMemoria, tmp_path: Path) -> None:
    diario: list[str] = []
    abrindo = threading.Lock()
    threads: dict[int, int] = {}
    por_janela: dict[int, list[str]] = defaultdict(list)

    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        assert abrindo.acquire(blocking=False), "duas janelas abrindo juntas"
        threads[numero] = threading.get_ident()
        diario.append(f"abriu {numero}")
        time.sleep(0.02)
        abrindo.release()
        yield numero
        assert threads[numero] == threading.get_ident()
        diario.append(f"fechou {numero}")

    def processar(item: Any, janela: int) -> None:
        por_janela[janela].append(item.chave)
        diario.append(f"item {item.chave}")
        if item.chave == "1":
            time.sleep(0.4)
            raise ErroDeNegocio("CNPJ inválido")  # não prova que o login funcionou
        time.sleep(0.05)
        diario.append(f"pronto {item.chave}")

    with nova(transporte, tmp_path, job(9)) as a:
        a.rodar_lote(processar, janelas=3, abrir_janela=abrir, primeira_sozinha=True)
    assert diario.index("abriu 2") > diario.index("pronto 2")
    assert sorted(x for x in diario if x.startswith("fechou")) == ["fechou 1", "fechou 2", "fechou 3"]
    assert len(por_janela) == 3 and sorted(sum(por_janela.values(), [])) == list("123456789")


def test_grupo_inteiro_fica_na_mesma_janela_com_a_matriz_primeiro(transporte: TransporteMemoria, tmp_path: Path) -> None:
    itens = [{"chave": c, "grupo": g} for c, g in (("12", "1"), ("1", "1"), ("2", "2"), ("22", "2"), ("13", "1"), ("3", None))]
    vistos: list[tuple[int, str]] = []

    def processar(item: Any) -> None:
        vistos.append((threading.get_ident(), item.chave))
        time.sleep(0.02)
        if item.chave == "2":
            raise ErroDeNegocio("sem cadastro")

    with nova(transporte, tmp_path) as a:
        r = a.rodar_lote(processar, itens, janelas=3, grupo_depende_do_primeiro=True)
    onde = {c: t for t, c in vistos}
    assert onde["1"] == onde["12"] == onde["13"]
    assert [c for _, c in vistos if c.startswith("1")] == ["1", "12", "13"]
    assert "22" not in onde and "22" in r.ignorados


def test_janela_perdida_sai_e_as_outras_terminam(transporte: TransporteMemoria, tmp_path: Path) -> None:
    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        yield numero

    usadas: list[int] = []

    def processar(item: Any, janela: int) -> None:
        usadas.append(janela)
        time.sleep(0.05)
        if janela == 2:
            raise JanelaPerdida("a janela foi fechada")

    with nova(transporte, tmp_path, job(8)) as a:
        r = a.rodar_lote(processar, janelas=3, abrir_janela=abrir)
    # O item da janela que saiu volta para a fila e outra janela faz: nenhum fica com erro.
    assert usadas.count(2) == 1 and r.erros == {} and len(r.ok) == 8
    situacoes = [e["payload"]["situacao"] for e in transporte.recebidos if e["type"] == "item.concluido"]
    assert situacoes.count("cancelado") == 1 and situacoes.count("ok") == 8
    assert fim(transporte)["situacao"] == "ok"


def test_janela_que_acabou_a_fila_espera_o_item_que_pode_voltar(transporte: TransporteMemoria, tmp_path: Path) -> None:
    """A janela 1 termina a fila enquanto a 2 ainda está no item dela; a 2 cai: a 1 não pode ter ido embora."""
    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        yield numero

    feitos: list[tuple[int, str]] = []

    def processar(item: Any, janela: int) -> None:
        if janela == 2:
            time.sleep(0.5)  # a 1 acaba os outros antes
            raise JanelaPerdida("a janela caiu")
        feitos.append((janela, item.chave))

    with nova(transporte, tmp_path, job(4)) as a:
        r = a.rodar_lote(processar, janelas=2, abrir_janela=abrir)
    assert r.erros == {} and sorted(r.ok) == ["1", "2", "3", "4"] and all(j == 1 for j, _ in feitos)


def test_item_devolvido_volta_uma_vez_so(transporte: TransporteMemoria, tmp_path: Path) -> None:
    """Se o item derruba também a segunda janela, não roda a fila inteira: na segunda vez fica com erro."""
    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        yield numero

    feitos: list[str] = []

    def processar(item: Any, janela: int) -> None:
        feitos.append(item.chave)
        time.sleep(0.02)
        if item.chave == "7":  # perto do fim: todas as janelas já terminaram um item
            raise JanelaPerdida("a janela caiu")

    with nova(transporte, tmp_path, job(8)) as a:
        r = a.rodar_lote(processar, janelas=3, abrir_janela=abrir)
    assert feitos.count("7") == 2 and list(r.erros) == ["7"] and len(r.ok) == 7


def test_janelas_que_saem_no_primeiro_item_nao_gastam_a_volta(transporte: TransporteMemoria, tmp_path: Path) -> None:
    """As janelas 2 e 3 não entram (abrem uma depois da outra e pegam o mesmo item): o item segue para a janela 1."""
    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        yield numero

    def processar(item: Any, janela: int) -> None:
        time.sleep(0.02)
        if janela > 1:
            raise JanelaPerdida(f"a janela {janela} não entrou")

    with nova(transporte, tmp_path, job(8)) as a:
        r = a.rodar_lote(processar, janelas=3, abrir_janela=abrir)
    assert r.erros == {} and len(r.ok) == 8


def test_sem_nenhuma_janela_o_lote_para_com_erro(transporte: TransporteMemoria, tmp_path: Path) -> None:
    chamadas: list[str] = []

    def processar(item: Any) -> None:
        chamadas.append(item.chave)
        raise JanelaPerdida("a janela foi fechada")

    with pytest.raises(ErroFatal, match="a janela foi fechada"):
        with nova(transporte, tmp_path, job(8)) as a:
            a.rodar_lote(processar, janelas=3)
    # Cada janela perde um item e sai; o item de uma janela que caiu pode ter ido para outra.
    assert fim(transporte)["situacao"] == "erro" and len(chamadas) == 3
    assert set(itens_concluidos(transporte)) == set(chamadas)


def test_tentar_nao_repete_janela_perdida(transporte: TransporteMemoria, tmp_path: Path) -> None:
    chamadas: list[int] = []

    def funcao() -> None:
        chamadas.append(1)
        raise JanelaPerdida("fechou")

    with pytest.raises(JanelaPerdida), nova(transporte, tmp_path) as a:
        a.tentar(funcao, vezes=3, espera_s=0)
    assert len(chamadas) == 1 and not issubclass(JanelaPerdida, ErroTemporario)


@pytest.mark.parametrize("numero", [1, 2])
def test_janela_que_nao_abre(transporte: TransporteMemoria, tmp_path: Path, numero: int) -> None:
    """A primeira: a execução termina com erro, como sem janelas. Outra: fica no log e as demais seguem."""
    @contextmanager
    def abrir(n: int) -> Iterator[int]:
        if n == numero:
            raise ErroDeNegocio("o Chrome não aceitou a conexão")
        yield n

    def rodar() -> Any:
        with nova(transporte, tmp_path, job(6)) as a:
            return a.rodar_lote(lambda item, janela: time.sleep(0.02), janelas=2, abrir_janela=abrir)

    if numero == 1:
        with pytest.raises(ErroDeNegocio, match="não aceitou"):
            rodar()
        assert fim(transporte)["situacao"] == "erro"
    else:
        assert len(rodar().ok) == 6
        assert any("janela 2 não abriu" in e["payload"]["texto"] for e in transporte.recebidos if e["type"] == "log")


def test_erro_fatal_numa_janela_para_todas(transporte: TransporteMemoria, tmp_path: Path) -> None:
    finais: list[Any] = []

    def processar(item: Any) -> None:
        time.sleep(0.1)
        if item.chave == "2":
            raise ErroFatal("o login foi recusado")

    with pytest.raises(ErroFatal, match="login"):
        with nova(transporte, tmp_path, job(30)) as a:
            a.rodar_lote(processar, janelas=3, finalizar=finais.append)
    assert finais and finais[0].fatal == "o login foi recusado" and finais[0].feitos <= 6


def test_parar_depois_do_item_vale_para_todas_as_janelas(transporte: TransporteMemoria, tmp_path: Path) -> None:
    finais: list[Any] = []

    def processar(item: Any) -> None:
        if item.chave == "2":
            transporte.comandos_pendentes.append(PARAR)
        time.sleep(0.15)

    with pytest.raises(ParadaSolicitada):
        with nova(transporte, tmp_path, job(20)) as a:
            a.rodar_lote(processar, janelas=3, finalizar=finais.append)
    assert finais[0].parado and 2 <= finais[0].feitos <= 6
    assert all(s == "ok" for s, _ in itens_concluidos(transporte).values())
    assert fim(transporte)["situacao"] == "interrompida"


def test_cancelar_encerra_todas_e_nao_deixa_item_aberto(transporte: TransporteMemoria, tmp_path: Path) -> None:
    fechadas: list[int] = []

    @contextmanager
    def abrir(numero: int) -> Iterator[int]:
        try:
            yield numero
        finally:
            fechadas.append(numero)

    def processar(item: Any, janela: int) -> None:
        if item.chave == "3":
            transporte.comandos_pendentes.append(CANCELAR)
        a.dormir(30)

    inicio = time.monotonic()
    with pytest.raises(ParadaSolicitada):
        with nova(transporte, tmp_path, job(20)) as a:
            a.rodar_lote(processar, janelas=3, abrir_janela=abrir)
    assert time.monotonic() - inicio < 15 and sorted(fechadas) == [1, 2, 3]
    assert itens_concluidos(transporte) == {c: ("cancelado", None) for c in "123"}


def test_erro_provocado_pelo_cancelamento_nao_vira_erro_do_item(transporte: TransporteMemoria, tmp_path: Path) -> None:
    """Cancelar fecha a janela por fora: a automação vê "janela fechada", mas o item foi cancelado, não deu errado."""
    fechada = threading.Event()

    def processar(item: Any) -> None:
        if item.chave == "2":
            transporte.comandos_pendentes.append(CANCELAR)
        assert fechada.wait(10)
        raise ErroTemporario("a janela foi fechada")

    with pytest.raises(ParadaSolicitada):
        with nova(transporte, tmp_path, job(9)) as a:
            a.ao_cancelar(fechada.set)
            a.rodar_lote(processar, janelas=2)
    assert itens_concluidos(transporte) == {c: ("cancelado", None) for c in "12"}


def test_interrupcao_com_janela_presa_fecha_os_itens_abertos(transporte: TransporteMemoria, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    import _thread

    from portal_automacoes import lote

    monkeypatch.setattr(lote, "ESPERA_DAS_JANELAS_S", 0.2)
    solta = threading.Event()
    a = nova(transporte, tmp_path, job(6))
    a._interromper_principal = _thread.interrupt_main

    def processar(item: Any) -> None:
        if item.chave == "2":
            transporte.comandos_pendentes.append(CANCELAR)
        solta.wait(20)  # presa fora do alcance do SDK (ex.: o navegador não responde)

    try:
        with pytest.raises(KeyboardInterrupt), a:
            a.rodar_lote(processar, janelas=2)
        assert itens_concluidos(transporte) == {"1": ("cancelado", None), "2": ("cancelado", None)}
        assert fim(transporte)["situacao"] == "interrompida"
    finally:
        solta.set()


def test_monitor_a_parte_continua_vendo_o_item_da_automacao(transporte: TransporteMemoria, tmp_path: Path) -> None:
    with nova(transporte, tmp_path) as a, a.item("77"):
        t = threading.Thread(target=lambda: a.log("do monitor"))
        t.start()
        t.join()
        with a.janela(), a.item("88"):
            a.log("da janela")
        a.log("da principal")
    logs = {e["payload"]["texto"]: e["payload"].get("item") for e in transporte.recebidos if e["type"] == "log"}
    assert logs == {"do monitor": "77", "da janela": "88", "da principal": "77"}


def test_uma_janela_so_tambem_usa_abrir_janela(transporte: TransporteMemoria, tmp_path: Path) -> None:
    recebidos: list[Any] = []

    @contextmanager
    def abrir(numero: int) -> Iterator[str]:
        yield f"janela {numero}"

    with nova(transporte, tmp_path, job(2)) as a:
        a.rodar_lote(lambda item, janela: recebidos.append((threading.current_thread(), janela)), abrir_janela=abrir)
        with pytest.raises(ValueError, match="de 1 a"):
            a.rodar_lote(lambda item: None, janelas=0)
    assert recebidos == [(threading.main_thread(), "janela 1")] * 2
