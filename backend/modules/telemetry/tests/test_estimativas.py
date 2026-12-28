"""As 11 regras de estimativa, uma por bloco. Os nomes dizem a regra."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from modules.telemetry.domain.estimativas import (
    AMOSTRAS,
    CONFIGURACAO_MUDOU,
    SEM_HISTORICO,
    Base,
    EstimativaEtapa,
    EtapaDeclarada,
    Medicao,
    duracao_liquida,
    estimar_etapa,
    execucoes_concluidas,
    somar,
)

T0 = datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc)
AGORA = datetime(2026, 11, 9, 8, 0, tzinfo=timezone.utc)
RUBRICAS = EtapaDeclarada("rubricas", "Rubricas", por_item=True, por_tarefa=True)
TROCAR = EtapaDeclarada("trocar_empresa", "Trocar empresa", por_item=True)
INICIAR = EtapaDeclarada("iniciar", "Iniciar", por_item=False)
ASS = "sep=1"


def m(execucao: str, segundos: float, *, item: str | None = "5066", etapa: str = "trocar_empresa", dia: int = 1,
      situacao: str = "ok", tarefas: int = 0, assinatura: str = ASS, automacao: int = 1, fim: datetime | None = None) -> Medicao:
    return Medicao(execucao, automacao, etapa, item, assinatura, situacao, tarefas, segundos,
                   fim if fim is not None else T0 + timedelta(days=dia))


# -- Regra 1: cada item tem o seu histórico --------------------------------------------

def test_regra_1_o_historico_do_proprio_item_vale_antes_do_dos_outros() -> None:
    historico = [m(f"e{i}", 100, item="5081", dia=i) for i in range(1, 6)] + [m("e9", 40, item="5066", dia=3)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert (estimativa.segundos, estimativa.base) == (40, Base("item", 1))


def test_regra_1_item_sem_historico_usa_a_mediana_dos_outros_itens() -> None:
    historico = [m("e1", 100, item="5081"), m("e1", 60, item="5082"), m("e2", 80, item="5081", dia=2),
                 m("e2", 10, item="5083", dia=2, situacao="erro")]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert (estimativa.segundos, estimativa.base, estimativa.motivo) == (80, Base("outros_itens", 3), None)
    assert "este item ainda não tem histórico" in estimativa.base.texto()


def test_regra_1_item_que_so_falhou_nao_pega_o_dos_outros() -> None:
    historico = [m("e1", 100, item="5081"), m("e2", 30, item="5066", situacao="erro")]
    assert estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA).motivo == SEM_HISTORICO


def test_regra_1_outra_automacao_tambem_nao_serve() -> None:
    historico = [m("e1", 100, automacao=2)]
    assert estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA).segundos is None


# -- Regra 2: mediana das 5 últimas ----------------------------------------------------

def test_regra_2_mediana_das_5_ultimas_concluidas() -> None:
    # 7 execuções: as 2 mais antigas (1000 s) ficam fora; mediana de [10, 20, 30, 40, 900] = 30.
    tempos = [1000, 1000, 10, 20, 30, 40, 900]
    historico = [m(f"e{i}", s, dia=i) for i, s in enumerate(tempos, 1)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert estimativa.segundos == 30
    assert estimativa.base == Base("item", 5)
    assert AMOSTRAS == 5


def test_regra_2_mediana_nao_e_media() -> None:
    historico = [m("e1", 10, dia=1), m("e2", 20, dia=2), m("e3", 300, dia=3)]
    assert estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA).segundos == 20


def test_regra_2_com_menos_de_5_usa_as_que_existem() -> None:
    historico = [m("e1", 10, dia=1), m("e2", 30, dia=2)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert estimativa.segundos == 20
    assert estimativa.base == Base("item", 2)


# -- Regra 3: por tarefa ---------------------------------------------------------------

def test_regra_3_segundos_por_tarefa_vezes_tarefas_restantes() -> None:
    historico = [m("e1", 500, etapa="rubricas", tarefas=50, dia=1),   # 10 s/tarefa
                 m("e2", 600, etapa="rubricas", tarefas=50, dia=2),   # 12 s/tarefa
                 m("e3", 700, etapa="rubricas", tarefas=50, dia=3)]   # 14 s/tarefa
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=20)
    assert estimativa.segundos_por_tarefa == 12
    assert estimativa.segundos == 240
    assert estimativa.tarefas_restantes == 20
    assert estimativa.tarefas_origem == "declaradas"


def test_regra_3_retomada_so_conta_o_que_falta() -> None:
    historico = [m("e1", 500, etapa="rubricas", tarefas=50)]
    completa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=50)
    retomada = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=8)
    assert completa.segundos == 500
    assert retomada.segundos == 80


def test_regra_3_sem_tarefas_declaradas_usa_as_da_ultima_execucao_do_mesmo_item() -> None:
    historico = [m("e1", 300, etapa="rubricas", tarefas=30, dia=1),
                 m("e2", 400, etapa="rubricas", tarefas=40, dia=2),
                 m("x", 999, etapa="rubricas", tarefas=99, dia=3, item="5081")]
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA)
    assert estimativa.tarefas_restantes == 40
    assert estimativa.tarefas_origem == "ultima_execucao"
    assert estimativa.segundos == 400


def test_regra_3_nada_restante_estima_zero() -> None:
    historico = [m("e1", 500, etapa="rubricas", tarefas=50)]
    assert estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=0).segundos == 0
    assert estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=-3).segundos == 0


def test_regra_3_execucoes_sem_tarefa_nao_entram_na_taxa() -> None:
    historico = [m("e1", 500, etapa="rubricas", tarefas=0, dia=1), m("e2", 100, etapa="rubricas", tarefas=10, dia=2)]
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=1)
    assert estimativa.segundos_por_tarefa == 10
    assert estimativa.base == Base("item", 1)


def test_regra_3_so_execucoes_sem_tarefa_nao_tem_base() -> None:
    historico = [m("e1", 500, etapa="rubricas", tarefas=0)]
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=5)
    assert estimativa.segundos is None and estimativa.motivo == SEM_HISTORICO


# -- Regra 4: erro e interrompida não são base -----------------------------------------

@pytest.mark.parametrize("situacao", ["erro", "interrompida", "executando"])
def test_regra_4_etapa_que_nao_terminou_ok_nao_e_base(situacao: str) -> None:
    historico = [m("e1", 10, dia=1), m("e2", 5000, dia=2, situacao=situacao)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert estimativa.segundos == 10
    assert estimativa.base == Base("item", 1)


def test_regra_4_ultima_parte_com_erro_tira_a_execucao_inteira_da_base() -> None:
    historico = [m("e1", 100, dia=1, situacao="ok"), m("e1", 50, dia=2, situacao="erro"), m("e2", 30, dia=3)]
    concluidas = execucoes_concluidas(historico)
    assert [s for _, s, _ in concluidas] == [30]


@pytest.mark.parametrize("situacao", ["erro", "interrompida"])
def test_decisao_7_retomada_que_concluiu_soma_a_parte_que_falhou(situacao: str) -> None:
    historico = [m("e1", 50, etapa="rubricas", tarefas=30, dia=1, situacao=situacao),
                 m("e1", 40, etapa="rubricas", tarefas=20, dia=2, situacao="ok")]
    assert execucoes_concluidas(historico) == [(T0 + timedelta(days=2), 90, 50)]


def test_decisao_7_parte_ainda_aberta_tira_a_execucao() -> None:
    aberta = Medicao("e1", 1, "trocar_empresa", "5066", ASS, "executando", 0, 10, None)
    assert execucoes_concluidas([m("e1", 10, dia=1), aberta]) == []


def test_decisao_7_partes_ok_da_mesma_execucao_somam_numa_so() -> None:
    historico = [m("e1", 100, etapa="rubricas", tarefas=30, dia=1), m("e1", 60, etapa="rubricas", tarefas=20, dia=2)]
    concluidas = execucoes_concluidas(historico)
    assert concluidas == [(T0 + timedelta(days=2), 160, 50)]
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=10)
    assert estimativa.base == Base("item", 1)
    assert estimativa.segundos == pytest.approx(32)


def test_ordem_mais_recente_primeiro() -> None:
    historico = [m("velha", 1, dia=1), m("nova", 2, dia=3), m("meio", 3, dia=2)]
    assert [s for _, s, _ in execucoes_concluidas(historico)] == [2, 3, 1]


# -- Regra 5: etapa sem item usa todas as execuções da automação -------------------------

def test_regra_5_etapa_sem_item_usa_a_automacao_toda() -> None:
    historico = [m("e1", 20, etapa="iniciar", item=None, dia=1, assinatura=""),
                 m("e2", 30, etapa="iniciar", item=None, dia=2, assinatura="outra"),
                 m("e3", 40, etapa="iniciar", item="qualquer", dia=3)]
    estimativa = estimar_etapa(INICIAR, 1, "5066", ASS, historico, AGORA)
    assert estimativa.segundos == 30
    assert estimativa.base == Base("automacao", 3)
    assert estimativa.item is None


# -- Regra 6: configuração que muda o trabalho zera a base --------------------------------

def test_regra_6_mudou_a_configuracao_zera_a_base_com_motivo() -> None:
    historico = [m(f"e{i}", 100, dia=i, assinatura="sep=0") for i in range(1, 4)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", "sep=1", historico, AGORA)
    assert estimativa.segundos is None
    assert estimativa.motivo == CONFIGURACAO_MUDOU


def test_regra_6_so_usa_execucoes_com_a_configuracao_atual() -> None:
    historico = [m("e1", 100, dia=1, assinatura="sep=0"), m("e2", 20, dia=2, assinatura="sep=1")]
    estimativa = estimar_etapa(TROCAR, 1, "5066", "sep=1", historico, AGORA)
    assert estimativa.segundos == 20
    assert estimativa.base == Base("item", 1)


def test_regra_6_configuracao_antiga_que_nunca_concluiu_e_sem_historico() -> None:
    historico = [m("e1", 100, assinatura="sep=0", situacao="erro")]
    assert estimar_etapa(TROCAR, 1, "5066", "sep=1", historico, AGORA).motivo == SEM_HISTORICO


# -- Regra 7: pausas fora da duração ----------------------------------------------------

def test_regra_7_pausa_dentro_da_etapa_e_descontada() -> None:
    inicio, fim = T0, T0 + timedelta(minutes=10)
    liquida, pausa = duracao_liquida(inicio, fim, [(T0 + timedelta(minutes=2), T0 + timedelta(minutes=3))])
    assert (liquida, pausa) == (540, 60)


def test_regra_7_so_conta_a_parte_da_pausa_dentro_da_etapa() -> None:
    inicio, fim = T0 + timedelta(minutes=5), T0 + timedelta(minutes=10)
    pausas = [(T0, T0 + timedelta(minutes=6)), (T0 + timedelta(minutes=9), T0 + timedelta(minutes=20))]
    assert duracao_liquida(inicio, fim, pausas) == (180, 120)


def test_regra_7_pausas_sobrepostas_nao_descontam_duas_vezes() -> None:
    pausas = [(T0 + timedelta(minutes=1), T0 + timedelta(minutes=4)),
              (T0 + timedelta(minutes=2), T0 + timedelta(minutes=3)),
              (T0 + timedelta(minutes=3), T0 + timedelta(minutes=5)),
              (T0 + timedelta(minutes=7), T0 + timedelta(minutes=8))]
    assert duracao_liquida(T0, T0 + timedelta(minutes=10), pausas) == (300, 300)


def test_regra_7_pausa_aberta_vai_ate_o_fim() -> None:
    assert duracao_liquida(T0, T0 + timedelta(minutes=10), [(T0 + timedelta(minutes=8), None)]) == (480, 120)


def test_regra_7_pausa_fora_da_etapa_e_ignorada() -> None:
    pausas = [(T0 - timedelta(minutes=5), T0 - timedelta(minutes=1)), (T0 + timedelta(minutes=11), T0 + timedelta(minutes=12))]
    assert duracao_liquida(T0, T0 + timedelta(minutes=10), pausas) == (600, 0)


def test_regra_7_sem_pausa_e_fim_antes_do_inicio() -> None:
    assert duracao_liquida(T0, T0 + timedelta(seconds=90), []) == (90, 0)
    assert duracao_liquida(T0, T0 - timedelta(seconds=5), []) == (0, 0)


# -- Regra 8: só o que veio antes -------------------------------------------------------

def test_regra_8_so_entra_o_que_terminou_antes_do_corte() -> None:
    corte = T0 + timedelta(days=3)
    historico = [m("e1", 10, dia=1), m("e2", 20, dia=2), m("e3", 999, fim=corte), m("e4", 999, dia=5)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, corte)
    assert estimativa.segundos == 15
    assert estimativa.base == Base("item", 2)


def test_regra_8_a_propria_execucao_nunca_e_base() -> None:
    historico = [m("atual", 999, dia=1), m("e2", 20, dia=2)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA, execucao_atual="atual")
    assert estimativa.segundos == 20


def test_regra_8_medicao_sem_fim_nao_e_base() -> None:
    aberta = Medicao("e1", 1, "trocar_empresa", "5066", ASS, "ok", 0, 10, None)
    assert estimar_etapa(TROCAR, 1, "5066", ASS, [aberta], AGORA).segundos is None


# -- Regra 9: sem base, sem número -------------------------------------------------------

def test_regra_9_item_novo_sem_historico() -> None:
    estimativa = estimar_etapa(TROCAR, 1, "9999", ASS, [], AGORA)
    assert (estimativa.segundos, estimativa.base, estimativa.motivo) == (None, None, SEM_HISTORICO)


def test_regra_9_sem_base_fica_fora_da_soma_e_e_contada() -> None:
    soma = somar([EstimativaEtapa("a", "1", 100, Base("item", 5)), EstimativaEtapa("b", "1", None, None, SEM_HISTORICO),
                  EstimativaEtapa("c", "1", 50, Base("item", 2))])
    assert (soma.segundos, soma.sem_base, soma.total, soma.completa) == (150, 1, 3, False)


def test_regra_9_tudo_sem_base_soma_none_e_nao_zero() -> None:
    soma = somar([EstimativaEtapa("a", "1", None, None, SEM_HISTORICO)])
    assert soma.segundos is None
    assert soma.completa is False


# -- Regra 10: job = soma das etapas, execução = soma dos jobs -----------------------------

def test_regra_10_job_e_execucao_somam() -> None:
    job_a = somar([EstimativaEtapa("a", "1", 100, Base("item", 5)), EstimativaEtapa("b", "1", 20, Base("item", 5))])
    job_b = somar([EstimativaEtapa("a", "2", 30, Base("item", 1)), EstimativaEtapa("b", "2", None, None, SEM_HISTORICO)])
    execucao = somar([job_a, job_b])
    assert job_a.completa and job_a.segundos == 120
    assert (execucao.segundos, execucao.sem_base, execucao.total) == (150, 1, 4)


def test_regra_10_job_sem_nenhuma_base_conta_as_etapas_dele() -> None:
    vazio = somar([EstimativaEtapa("a", "1", None, None, SEM_HISTORICO), EstimativaEtapa("b", "1", None, None, SEM_HISTORICO)])
    execucao = somar([vazio, somar([EstimativaEtapa("a", "2", 10, Base("item", 1))])])
    assert (execucao.segundos, execucao.sem_base, execucao.total) == (10, 2, 3)


def test_regra_10_soma_zero_e_numero() -> None:
    assert somar([EstimativaEtapa("a", "1", 0, Base("item", 1))]).segundos == 0
    assert somar([EstimativaEtapa("a", "1", 0, Base("item", 1))]).completa is True


# -- Regra 11: toda estimativa diz de onde veio --------------------------------------------

def test_regra_11_base_descreve_a_origem() -> None:
    assert Base("item", 5).texto() == "últimas 5 execuções do item"
    assert Base("automacao", 3).texto() == "últimas 3 execuções da automação"
    assert Base("item", 1).texto() == "última execução do item"


def test_regra_11_estimativa_com_numero_sempre_tem_base() -> None:
    historico = [m("e1", 10)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA)
    assert estimativa.segundos is not None and estimativa.base is not None and estimativa.motivo is None


# -- Casos de borda apontados pelo teste de mutação -------------------------------------
# Chaves montadas em tempo de execução: literais iguais são o mesmo objeto no CPython, e
# um "is" trocado por "==" passaria despercebido. No Portal as chaves vêm do banco.

def _texto(*partes: str) -> str:
    return "".join(partes)


def test_borda_item_com_chave_menor_nao_serve_de_base() -> None:
    historico = [m("e1", 100, item="5000")]
    assert estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA).base == Base("outros_itens", 1)  # nunca "item"


def test_borda_chaves_iguais_vindas_do_banco_sao_o_mesmo_item() -> None:
    historico = [m("e1", 40, item=_texto("50", "66"), etapa=_texto("trocar", "_empresa"), assinatura=_texto("sep", "=1"))]
    estimativa = estimar_etapa(TROCAR, 1, str(5066), _texto("sep=", "1"), historico, AGORA,
                               execucao_atual=_texto("outra", "-execucao"))
    assert estimativa.segundos == 40


def test_borda_automacao_com_id_menor_nao_serve_de_base() -> None:
    historico = [m("e1", 100, automacao=7)]
    assert estimar_etapa(TROCAR, 8, "5066", ASS, historico, AGORA).segundos is None


def test_borda_ids_grandes_de_automacao_iguais_valem() -> None:
    historico = [m("e1", 30, automacao=int("100000"))]
    assert estimar_etapa(TROCAR, int("100000"), "5066", ASS, historico, AGORA).segundos == 30


@pytest.mark.parametrize("outra", ["a_antes", "z_depois"])
def test_borda_outra_etapa_nao_serve_de_base(outra: str) -> None:
    historico = [m("e1", 100, etapa=outra)]
    assert estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA).segundos is None


def test_borda_configuracao_maior_tambem_nao_serve() -> None:
    historico = [m("e1", 100, assinatura="sep=1")]
    estimativa = estimar_etapa(TROCAR, 1, "5066", "sep=0", historico, AGORA)
    assert estimativa.motivo == CONFIGURACAO_MUDOU


def test_borda_execucao_atual_igual_vinda_do_banco_e_excluida() -> None:
    historico = [m(_texto("ex", "ec-1"), 999, dia=1), m("e2", 20, dia=2)]
    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, historico, AGORA, execucao_atual=_texto("exec", "-1"))
    assert estimativa.segundos == 20


def test_borda_execucao_com_uma_tarefa_entra_na_taxa() -> None:
    historico = [m("e1", 12, etapa="rubricas", tarefas=1)]
    estimativa = estimar_etapa(RUBRICAS, 1, "5066", ASS, historico, AGORA, tarefas_restantes=3)
    assert estimativa.segundos_por_tarefa == 12
    assert estimativa.segundos == 36


def test_borda_pausa_vazia_antes_de_uma_valida_nao_interrompe_o_desconto() -> None:
    pausas = [(T0 + timedelta(minutes=1), T0 + timedelta(minutes=1)),   # vazia
              (T0 + timedelta(minutes=5), T0 + timedelta(minutes=6))]
    assert duracao_liquida(T0, T0 + timedelta(minutes=10), pausas) == (540, 60)


def test_borda_etapa_e_por_item_por_padrao_e_nao_por_tarefa() -> None:
    etapa = EtapaDeclarada("trocar_empresa", "Trocar empresa")
    assert (etapa.por_item, etapa.por_tarefa) == (True, False)
    historico = [m("e1", 10, item="5081")]
    assert estimar_etapa(etapa, 1, "5066", ASS, historico, AGORA).base == Base("outros_itens", 1)


def test_borda_pausa_contida_em_outra_nao_encurta_a_maior() -> None:
    pausas = [(T0 + timedelta(minutes=1), T0 + timedelta(minutes=4)),
              (T0 + timedelta(minutes=2), T0 + timedelta(minutes=3))]
    assert duracao_liquida(T0, T0 + timedelta(minutes=10), pausas) == (420, 180)


def test_borda_estimativas_sao_imutaveis() -> None:
    import dataclasses

    estimativa = estimar_etapa(TROCAR, 1, "5066", ASS, [m("e1", 10)], AGORA)
    with pytest.raises(dataclasses.FrozenInstanceError):
        estimativa.segundos = 1  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        Base("item", 1).amostras = 2  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        TROCAR.por_item = False  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        m("e1", 1).duracao_s = 2  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        somar([]).segundos = 1  # type: ignore[misc]


def test_borda_soma_vazia() -> None:
    soma = somar([])
    assert (soma.segundos, soma.sem_base, soma.total, soma.completa) == (None, 0, 0, False)


def test_borda_situacao_ok_vinda_do_banco_vale() -> None:
    historico = [m("e1", 25, situacao=_texto("o", "k"))]
    assert execucoes_concluidas(historico) == [(T0 + timedelta(days=1), 25, 0)]


def test_borda_execucao_aberta_nao_tira_as_outras() -> None:
    aberta = Medicao("aberta", 1, "trocar_empresa", "5066", ASS, "executando", 0, 10, None)
    historico = [aberta, m("concluida", 30, dia=2), m("com_erro", 99, dia=3, situacao="erro"), m("outra", 50, dia=4)]
    assert [s for _, s, _ in execucoes_concluidas(historico)] == [50, 30]


def test_itens_ao_mesmo_tempo_conta_janelas_e_nao_a_fila() -> None:
    from modules.telemetry.domain.estimativas import itens_ao_mesmo_tempo

    def em(s: int):
        return AGORA + timedelta(seconds=s)

    em_fila = [("1", em(0), em(5)), ("1", em(5), em(9)), ("2", em(9), em(20)), ("3", em(20), None)]
    assert itens_ao_mesmo_tempo(em_fila, em(30)) == 1
    tres = [("1", em(0), em(5)), ("2", em(1), None), ("3", em(2), None), ("4", em(6), None)]
    assert itens_ao_mesmo_tempo(tres, em(30)) == 3
    assert itens_ao_mesmo_tempo([], em(0)) == 1


def test_falta_divide_os_itens_pelas_janelas_e_mantem_as_etapas_sem_item() -> None:
    from types import SimpleNamespace

    from modules.telemetry.application.use_cases.estimates import QueueEstimates

    snapshot = {"|relatorio": {"item": None, "segundos": 30.0}} | {f"{i}|perfil": {"item": str(i), "segundos": 100.0} for i in range(6)}
    medidas: list = []
    passos = SimpleNamespace(snapshot=lambda _t: snapshot, for_execution=lambda _e: medidas)
    fila = QueueEstimates(passos, None, None, lambda _j: "t1")
    agora = AGORA + timedelta(seconds=10)
    assert fila.restante("e", "j", AGORA, agora) == (620.0, None)
    medidas += [SimpleNamespace(item_key=str(i), started_at=AGORA, completed_at=None, execution_attempt_id="t1") for i in range(3)]
    assert fila.restante("e", "j", AGORA, agora) == (220.0, None)


# -- Regra 12: a execução inteira ----------------------------------------------------------

def _resumo(n: int, liquida: float, itens: int, janelas: int = 1, situacao: str = "succeeded", pausa: float = 0):
    from modules.telemetry.domain.estimativas import ResumoDeExecucao

    return ResumoDeExecucao(f"x{n}", situacao, T0 + timedelta(days=n), T0 + timedelta(days=n, seconds=liquida + pausa),
                            liquida + pausa, pausa, itens, itens, 0, janelas)


def test_regra_12_tempo_por_item_vezes_itens_dividido_pelas_janelas() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    # 40 itens em 3 janelas levaram 800 s (sem a pausa de 5 min): 60 s por item numa janela.
    resumos = [_resumo(1, 1200, 20, 1), _resumo(2, 800, 40, 3, pausa=300), _resumo(3, 50, 1, 1, situacao="failed")]
    estimativa = estimar_execucao(resumos)
    # Sem dizer quantos: a mediana dos itens (30) e as janelas da mais recente (3).
    assert (estimativa.por_item_s, estimativa.itens, estimativa.janelas, estimativa.amostras) == (60, 30, 3, 2)
    assert estimativa.segundos == 600
    assert estimar_execucao(resumos, itens=10, janelas=2).segundos == 300


def test_regra_12_uma_rodada_de_um_item_so_nao_encolhe_a_previsao() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    resumos = [_resumo(1, 2400, 40), _resumo(2, 2400, 40), _resumo(3, 60, 1)]
    assert estimar_execucao(resumos).itens == 40 and estimar_execucao(resumos).segundos == 2400


def test_regra_12_sem_itens_usa_a_mediana_das_execucoes_e_sem_nada_nao_inventa() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    assert estimar_execucao([_resumo(1, 100, 0), _resumo(2, 300, 0), _resumo(3, 200, 0)]).segundos == 200
    vazia = estimar_execucao([_resumo(1, 100, 3, situacao="failed")])
    assert (vazia.segundos, vazia.base) == (None, "sem_historico")


# -- Regra 12 aprendida (ADR-098): preparação + itens pelas janelas + encerramento ------------------

def _medida(n: int, duracoes: dict[str, float], janelas: int = 1, antes: float = 30, depois: float = 10,
            maquina: str | None = "m1", folga: float = 1.0, situacao: str = "succeeded"):
    """Execução com o tempo de cada item: o trecho dos itens é a soma ÷ janelas × ``folga`` (troca de item)."""
    from modules.telemetry.domain.estimativas import ResumoDeExecucao

    itens_s = sum(duracoes.values()) / janelas * folga
    total = antes + itens_s + depois
    inicio = T0 + timedelta(days=n)
    return ResumoDeExecucao(f"x{n}", situacao, inicio, inicio + timedelta(seconds=total), total, 0, len(duracoes),
                            len(duracoes), 0, janelas, maquina, antes, itens_s, depois, tuple(sorted(duracoes.items())))


def test_regra_12_aprendida_separa_a_preparacao_dos_itens() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    # Rodou com 10 e com 2 empresas: cada uma leva 60 s, e abrir + login leva 30 s, o relatório 10 s.
    resumos = [_medida(1, {f"c{i}": 60 for i in range(10)}), _medida(2, {"c0": 60, "c1": 60})]
    e = estimar_execucao(resumos, itens=20)
    assert (e.base, e.antes_s, e.depois_s, e.por_item_s, e.segundos) == ("aprendida", 30, 10, 60, 30 + 20 * 60 + 10)
    # A regra antiga dividia a preparação pelos itens: 2 empresas "custavam" 80 s cada.
    assert estimar_execucao(resumos, itens=1).segundos == 100


def test_regra_12_aprendida_cada_empresa_com_o_seu_tempo() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    resumos = [_medida(1, {"lenta": 300, "a": 60, "b": 60}), _medida(2, {"lenta": 280, "a": 50, "b": 70})]
    e = estimar_execucao(resumos, chaves=["lenta", "a", "nova"])
    assert e.com_tempo_proprio == 2
    assert dict(e.por_chave) == {"lenta": 290, "a": 55, "nova": e.por_item_s}
    assert e.segundos == 30 + 290 + 55 + e.por_item_s + 10


def test_regra_12_aprendida_janelas_dividem_e_o_aproveitamento_entra() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    # 12 empresas em 3 janelas, 60 s cada, com 10% de folga na troca: 12 × 60 ÷ 3 × 1,1 = 264 s.
    resumos = [_medida(1, {f"c{i}": 60 for i in range(12)}, janelas=3, folga=1.1)]
    e = estimar_execucao(resumos)
    assert (e.janelas, e.itens, round(e.aproveitamento, 2), round(e.itens_s), e.ritmo_das_janelas) == (3, 12, 1.1, 264, "medido")
    # Menos itens que janelas: o item mais demorado manda.
    assert estimar_execucao(resumos, itens=2).itens_s == 60


def test_regra_12_aprendida_mais_janelas_deixam_cada_item_mais_lento() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    # Numa janela, 60 s por empresa; com 3 janelas a máquina divide e cada uma leva 90 s.
    resumos = [_medida(1, {"a": 60, "b": 60, "c": 60}), _medida(2, {f"c{i}": 90 for i in range(6)}, janelas=3)]
    assert estimar_execucao(resumos, chaves=["a", "b", "c"], janelas=3).por_chave == (("a", 90), ("b", 90), ("c", 90))
    assert estimar_execucao(resumos, chaves=["a"], janelas=1).por_chave == (("a", 60),)
    # Sem nenhuma execução com 4 janelas: supõe o ritmo de cada amostra e diz isso.
    assert estimar_execucao(resumos, janelas=4).ritmo_das_janelas == "suposto"


def test_regra_12_aprendida_maquina_mais_lenta() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    resumos = [_medida(1, {"a": 100, "b": 100}, maquina="lenta"), _medida(2, {"a": 50, "b": 50}, maquina="rapida"),
               _medida(3, {"a": 50, "b": 50}, maquina="rapida")]
    lenta = estimar_execucao(resumos, chaves=["a", "b"], maquina="lenta")
    assert (lenta.fator_maquina, lenta.por_chave) == (2.0, (("a", 100), ("b", 100)))
    rapida = estimar_execucao(resumos, chaves=["a", "b"], maquina="rapida")
    assert (rapida.fator_maquina, rapida.por_chave) == (0.5, (("a", 50), ("b", 50)))
    assert estimar_execucao(resumos, chaves=["a"], maquina="nunca_rodou").fator_maquina is None


def test_regra_12_aprendida_so_com_as_que_deram_certo_e_antigas_seguem_a_regra_velha() -> None:
    from modules.telemetry.domain.estimativas import estimar_execucao

    assert estimar_execucao([_medida(1, {"a": 60}, situacao="failed")]).base == "sem_historico"
    # Execução antiga, sem o tempo de cada item: a conta de antes.
    assert estimar_execucao([_resumo(1, 1200, 20)]).base == "por_item"


def test_falta_pela_execucao_conta_os_itens_que_faltam() -> None:
    from modules.telemetry.domain.estimativas import falta_pela_execucao

    prevista = {"segundos": 400, "antes_s": 30, "depois_s": 10, "por_item_s": 60, "itens": 6, "janelas": 3,
                "aproveitamento": 1.0, "por_chave": {f"c{i}": 60 for i in range(6)}}
    inicio = AGORA

    def em(s: float):
        return AGORA + timedelta(seconds=s)

    # Antes de qualquer item: o que falta da preparação + 6 × 60 ÷ 3 + o encerramento.
    assert falta_pela_execucao(prevista, [], inicio, em(10)) == 20 + 120 + 10
    # 3 rodando há 20 s e 3 esperando: (3 × 40 + 3 × 60) ÷ 3 + 10.
    rodando = [(f"c{i}", em(30), None) for i in range(3)]
    assert falta_pela_execucao(prevista, rodando, inicio, em(50)) == 100 + 10
    # Todos terminaram há 4 s: só o resto do encerramento.
    feitos = [(f"c{i}", em(30), em(100)) for i in range(6)]
    assert falta_pela_execucao(prevista, feitos, inicio, em(104)) == 6
    # Passou do encerramento: sem número (acima do previsto).
    assert falta_pela_execucao(prevista, feitos, inicio, em(200)) is None
    # Sem itens: o total menos o decorrido.
    assert falta_pela_execucao({"segundos": 100}, [], inicio, em(30)) == 70
