"""Máquinas em ordem de prioridade no Executar (17/12/2026): o job vai à primeira livre da lista da pessoa,
nunca a uma máquina fora dela; com todas ocupadas, à que liberar antes (empate: a que vem antes na lista)."""

from __future__ import annotations

from datetime import UTC, datetime

from modules.dispatch.domain.fila import TELA, EmExecucao, JobNaFila, Maquina, prever, proximo_job

AGORA = datetime(2026, 12, 17, 9, 0, tzinfo=UTC)


def _job(em_ordem: tuple[str, ...] = (), compativeis: tuple[str, ...] = ("A", "B", "C"), id: str = "j1") -> JobNaFila:
    return JobNaFila(id=id, pool=TELA, prioridade=0, lote="l", enfileirado_em=AGORA, estimativa_s=600,
                     maquinas_compativeis=frozenset(compativeis), maquinas_em_ordem=em_ordem)


def _maquina(id: str, ocupada_por_s: float | None = None, online: bool = True) -> Maquina:
    rodando = () if ocupada_por_s is None else (EmExecucao(f"outro-{id}", TELA, ocupada_por_s),)
    return Maquina(id, online, {TELA: 1}, rodando)


def test_vai_a_primeira_da_lista_mesmo_com_outra_livre_antes_na_ordem_alfabetica() -> None:
    job = _job(("C", "A"))
    maquinas = [_maquina("A"), _maquina("C")]
    livres = {"A", "C"}
    # A vem antes no despacho (ordem do id), mas a pessoa pôs C primeiro: A deixa o job para C.
    assert proximo_job(maquinas[0], TELA, [job], livres) is None
    assert proximo_job(maquinas[1], TELA, [job], livres) == job
    assert prever([job], maquinas, AGORA)[0].maquina_id == "C"


def test_primeira_ocupada_vai_para_a_segunda() -> None:
    job = _job(("C", "A"))
    maquinas = [_maquina("A"), _maquina("C", ocupada_por_s=300)]
    assert proximo_job(maquinas[0], TELA, [job], {"A"}) == job
    assert prever([job], maquinas, AGORA)[0].maquina_id == "A"


def test_maquina_fora_da_lista_nunca_recebe() -> None:
    job = _job(("C", "A"))
    b = _maquina("B")
    assert proximo_job(b, TELA, [job], {"B"}) is None
    previsao = prever([job], [b, _maquina("A", 300), _maquina("C", 600)], AGORA)[0]
    assert previsao.maquina_id == "A"  # a da lista que libera antes, não a B livre


def test_todas_ocupadas_espera_a_que_liberar_antes_e_no_empate_a_da_frente() -> None:
    job = _job(("C", "A"))
    assert prever([job], [_maquina("A", 300), _maquina("C", 900)], AGORA)[0].maquina_id == "A"
    assert prever([job], [_maquina("A", 300), _maquina("C", 300)], AGORA)[0].maquina_id == "C"


def test_primeira_sem_sinal_nao_segura_o_job() -> None:
    job = _job(("C", "A"))
    c_sem_sinal = _maquina("C", online=False)
    assert proximo_job(_maquina("A"), TELA, [job], {"A"}) == job  # C sem sinal não está entre as livres
    assert prever([job], [_maquina("A"), c_sem_sinal], AGORA)[0].maquina_id == "A"


def test_maquina_da_lista_que_saiu_das_compativeis_fica_de_fora() -> None:
    job = _job(("C", "A"), compativeis=("A", "B"))
    assert proximo_job(_maquina("C"), TELA, [job], {"A", "C"}) is None
    assert proximo_job(_maquina("A"), TELA, [job], {"A", "C"}) == job


def test_sem_lista_continua_como_antes() -> None:
    job = _job()
    assert proximo_job(_maquina("A"), TELA, [job], {"A", "B"}) == job
    assert prever([job], [_maquina("A"), _maquina("B")], AGORA)[0].maquina_id == "A"


# Técnico › Como roda (17/12/2026): modo "aguardar", lista com todas desabilitadas, envelhecimento e o desvio.

def test_modo_aguardar_espera_a_preferencial_ocupada_mesmo_com_alternativa_livre() -> None:
    from dataclasses import replace

    job = replace(_job(("C", "A")), aguardar_preferida=True, restrita=True)
    assert proximo_job(_maquina("A"), TELA, [job], {"A"}) is None
    previsao = prever([job], [_maquina("A"), _maquina("C", 300)], AGORA)[0]
    assert previsao.maquina_id == "C"
    assert proximo_job(_maquina("C"), TELA, [job], {"C"}) == job


def test_modo_aguardar_com_preferencial_sem_sinal_fica_na_fila_com_o_motivo() -> None:
    from dataclasses import replace

    from modules.dispatch.domain.fila import MAQUINA_SEM_SINAL

    job = replace(_job(("C", "A")), aguardar_preferida=True, restrita=True)
    previsao = prever([job], [_maquina("A"), _maquina("C", online=False)], AGORA)[0]
    assert previsao.maquina_id is None and MAQUINA_SEM_SINAL in previsao.motivos


def test_lista_gravada_com_todas_desabilitadas_nao_cai_em_qualquer_maquina() -> None:
    from dataclasses import replace

    from modules.dispatch.domain.fila import NENHUMA_HABILITADA

    job = replace(_job(()), restrita=True)
    assert proximo_job(_maquina("A"), TELA, [job], {"A"}) is None
    previsao = prever([job], [_maquina("A")], AGORA)[0]
    assert previsao.maquina_id is None and previsao.motivos == (NENHUMA_HABILITADA,)


def test_envelhecimento_um_nivel_a_cada_30_minutos_ate_alta() -> None:
    from datetime import timedelta

    from modules.dispatch.domain.fila import prioridade_efetiva

    def depois(minutos: int, base: int) -> int:
        return prioridade_efetiva(base, AGORA, AGORA + timedelta(minutes=minutos))

    assert depois(29, -10) == -10          # Baixa ainda
    assert depois(30, -10) == 0            # Normal
    assert depois(60, -10) == 50           # Alta
    assert depois(600, -10) == 50          # não passa de Alta
    assert depois(30, 0) == 50
    assert depois(600, 100) == 100         # Crítica não muda
    assert depois(600, 50) == 50
    assert prioridade_efetiva(0, None, AGORA) == 0


def test_job_antigo_envelhecido_passa_a_frente_e_empate_vai_pela_chegada() -> None:
    from dataclasses import replace
    from datetime import timedelta

    from modules.dispatch.domain.fila import ordenar, prioridade_efetiva

    antigo = replace(_job(id="antigo"), enfileirado_em=AGORA - timedelta(minutes=65), prioridade_base=-10)
    antigo = replace(antigo, prioridade=prioridade_efetiva(-10, antigo.enfileirado_em, AGORA))
    novo_normal = replace(_job(id="novo"), prioridade=0)
    assert [j.id for j in ordenar([novo_normal, antigo])] == ["antigo", "novo"]  # Baixa de 65 min virou Alta
    a = replace(_job(id="a"), enfileirado_em=AGORA - timedelta(minutes=5))
    b = replace(_job(id="b"), enfileirado_em=AGORA - timedelta(minutes=10))
    assert [j.id for j in ordenar([a, b])] == ["b", "a"]


def test_motivo_do_desvio() -> None:
    from modules.dispatch.domain.fila import motivo_do_desvio

    job = _job(("C", "A"))
    assert motivo_do_desvio(job, "C", {"C": _maquina("C")}) is None
    assert motivo_do_desvio(job, "A", {"C": _maquina("C", 300)}) == "preferencial_ocupada"
    assert motivo_do_desvio(job, "A", {"C": _maquina("C", online=False)}) == "preferencial_sem_sinal"
    assert motivo_do_desvio(job, "A", {}) == "preferencial_nao_apta"
    assert motivo_do_desvio(_job(), "A", {}) is None
