"""Notificações (ADR-095): o que vira aviso, os textos, o padrão de cada perfil e quem recebe."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from modules.telemetry.domain.notificacoes import (
    CONCLUIDA,
    DISTRIBUICAO,
    FALHA,
    FILA_SEM_PROCESSAMENTO,
    INTERVENCAO,
    MAQUINA_INDISPONIVEL,
    MINHAS,
    NENHUMA,
    RECEBER,
    SELECIONADAS,
    TODAS,
    Destino,
    Escolha,
    Ocorrencia,
    Pessoa,
    PreferenciaInvalida,
    disponiveis,
    dos_tipos_antigos,
    destinatarios,
    endereco_valido,
    escolhas_de,
    fila_sem_processamento,
    fim_de_execucao,
    intervencao_por_motivo,
    maquina_indisponivel,
    padrao,
    recente,
    resultado_da_distribuicao,
    validar_escolhas,
)

AGORA = datetime(2026, 11, 10, 15, 0, tzinfo=UTC)


def todos(_p: Pessoa, _acao: str, _a: int) -> bool:
    return True


# --- fim de execução -----------------------------------------------------------------------------------------------

def test_concluida_diz_quantos_itens_e_e_um_aviso_so() -> None:
    o = fim_de_execucao("exe_1", "succeeded", 7, "GOB Parcelamentos Federais", AGORA, itens={"ok": 48, "total": 48},
                        solicitante=3)
    assert o is not None and o.evento == CONCLUIDA and o.chave == "fim:exe_1" and o.solicitante == 3
    assert o.titulo == "GOB Parcelamentos Federais"
    assert o.texto == "Execução concluída com sucesso. 48 itens processados."
    assert o.link == "/execucoes/exe_1" and "exe_1" not in o.texto


def test_parcial_resume_os_itens_com_falha() -> None:
    o = fim_de_execucao("exe_1", "partially_succeeded", 7, "GOB", AGORA, itens={"erro": 3, "ok": 45, "total": 48})
    assert o is not None and o.evento == FALHA and o.chave == "fim:exe_1"
    assert o.texto == "A execução terminou com 3 itens que apresentaram falha."


@pytest.mark.parametrize("situacao,texto", [
    ("failed", "A execução terminou com erro. Motivo: o Total não bateu"),
    ("timed_out", "A execução passou do tempo limite e foi encerrada."),
])
def test_falha_traz_o_motivo_curto(situacao: str, texto: str) -> None:
    o = fim_de_execucao("exe_1", situacao, 7, "Folha", AGORA, "o Total não bateu\nTraceback (most recent call last): ...")
    assert o is not None and o.evento == FALHA and o.texto == texto and "Traceback" not in o.texto


def test_cancelada_por_uma_pessoa_nao_avisa_e_pelo_portal_e_falha() -> None:
    assert fim_de_execucao("e", "cancelled", 7, "F", AGORA, "Cancelada por Ana") is None
    o = fim_de_execucao("e", "cancelled", 7, "F", AGORA, "Ninguém resolveu em 10 min: CAPTCHA no gov.br")
    assert o is not None and o.evento == FALHA and "Ninguém resolveu" in o.texto
    o = fim_de_execucao("e", "cancelled", 7, "F", AGORA, "Não começou a tempo: 15 min com máquina livre")
    assert o is not None and o.evento == FALHA


# --- intervenção ---------------------------------------------------------------------------------------------------

def test_intervencao_agrupa_pelo_motivo_e_a_chave_nao_muda_com_maiusculas() -> None:
    um = intervencao_por_motivo("e", "Documento não encontrado", ["a"], 7, "F", AGORA)
    varios = intervencao_por_motivo("e", "documento NÃO encontrado ", ["a", "b", "c"], 7, "F", AGORA)
    outro = intervencao_por_motivo("e", "Senha expirada", ["a"], 7, "F", AGORA)
    assert um.chave == varios.chave != outro.chave and um.evento == INTERVENCAO and um.link == "/pendencias"
    assert um.texto == "O item a precisa de uma pessoa: Documento não encontrado"
    assert varios.texto.startswith("3 itens precisam de uma pessoa")


# --- distribuição, máquina e fila ---------------------------------------------------------------------------------

def test_distribuicao_consolidada_com_o_texto_e_o_link_certos() -> None:
    ok = resultado_da_distribuicao("d", "concluida", 7, "GOB Parcelamentos Federais", "0.4.3", 5, 0, AGORA, 2)
    assert ok is not None and ok.evento == DISTRIBUICAO and ok.titulo == "GOB Parcelamentos Federais — v0.4.3"
    assert ok.texto == "Todas as máquinas selecionadas foram atualizadas." and ok.link == "/automations/7#tecnico"
    parcial = resultado_da_distribuicao("d", "com_problemas", 7, "GOB", "0.4.3", 4, 1, AGORA, 2)
    assert parcial is not None and parcial.texto == "4 máquinas atualizadas. 1 máquina apresentou falha."
    assert parcial.link == "/automations/7#distribuicao" and parcial.distribuidor == 2
    assert resultado_da_distribuicao("d", "em_andamento", 7, "GOB", "1", 1, 0, AGORA, 2) is None


def test_maquina_indisponivel_um_aviso_por_queda() -> None:
    sinal = AGORA - timedelta(minutes=3)
    o = maquina_indisponivel("m1", "MAQ10", sinal, False, AGORA)
    assert o is not None and o.evento == MAQUINA_INDISPONIVEL and o.texto == "MAQ10 está indisponível para processamento."
    assert o.chave == maquina_indisponivel("m1", "MAQ10", sinal, False, AGORA + timedelta(hours=1)).chave
    assert maquina_indisponivel("m1", "MAQ10", sinal, True, AGORA) is None
    assert maquina_indisponivel("m1", "MAQ10", None, False, AGORA) is None


def test_fila_sem_processamento_so_depois_da_tolerancia() -> None:
    assert fila_sem_processamento([], AGORA) is None
    assert fila_sem_processamento([AGORA - timedelta(minutes=10)], AGORA) is None
    o = fila_sem_processamento([AGORA - timedelta(minutes=40), AGORA - timedelta(minutes=20)], AGORA)
    assert o is not None and o.evento == FILA_SEM_PROCESSAMENTO and o.link == "/fila"
    assert o.texto == "2 execuções aguardando sem possibilidade de processamento."


def test_recente_e_de_24_horas() -> None:
    assert recente(AGORA - timedelta(hours=23), AGORA) and not recente(AGORA - timedelta(hours=25), AGORA)


# --- escolhas ------------------------------------------------------------------------------------------------------

def test_padrao_de_cada_perfil() -> None:
    operador = escolhas_de(None, gestor=False, distribui=False)
    assert set(operador) == {INTERVENCAO, CONCLUIDA, FALHA}
    assert all(e == Escolha(MINHAS, portal=True, email=False) for e in operador.values())
    admin = escolhas_de(None, gestor=True, distribui=True)
    assert admin[DISTRIBUICAO] == Escolha(MINHAS) and admin[MAQUINA_INDISPONIVEL] == Escolha(NENHUMA)
    assert admin[FILA_SEM_PROCESSAMENTO].abrangencia == NENHUMA
    assert padrao(DISTRIBUICAO, distribui=False).abrangencia == NENHUMA


def test_escolha_gravada_vale_mais_que_o_padrao_e_desligada_continua_desligada() -> None:
    gravadas = {CONCLUIDA: {"abrangencia": "nenhuma", "portal": True, "email": False}}
    escolhas = escolhas_de(gravadas, gestor=False, distribui=False)
    assert escolhas[CONCLUIDA].abrangencia == NENHUMA and escolhas[FALHA].abrangencia == MINHAS


def test_gravada_invalida_nao_liga_nada() -> None:
    escolhas = escolhas_de({FALHA: {"abrangencia": "tudo"}}, gestor=False, distribui=False)
    assert escolhas[FALHA].abrangencia == NENHUMA


def test_disponiveis_por_perfil() -> None:
    assert disponiveis(False, False) == (INTERVENCAO, CONCLUIDA, FALHA)
    assert DISTRIBUICAO in disponiveis(False, True) and MAQUINA_INDISPONIVEL not in disponiveis(False, True)
    assert MAQUINA_INDISPONIVEL in disponiveis(True, False)


def test_validar_recusa_evento_fora_do_perfil_e_automacao_que_nao_ve() -> None:
    with pytest.raises(PreferenciaInvalida):
        validar_escolhas({MAQUINA_INDISPONIVEL: {"abrangencia": "receber"}}, gestor=False, distribui=False)
    with pytest.raises(PreferenciaInvalida):
        validar_escolhas({FALHA: {"abrangencia": "selecionadas", "automacoes": [9]}}, False, False, lambda a: a != 9)
    with pytest.raises(PreferenciaInvalida):
        validar_escolhas({FALHA: {"abrangencia": "selecionadas", "automacoes": []}}, False, False)
    ok = validar_escolhas({FALHA: {"abrangencia": "selecionadas", "automacoes": [7, "8"], "email": True}}, False, False)
    assert ok == {FALHA: {"abrangencia": SELECIONADAS, "portal": True, "email": True, "automacoes": [7, 8]}}


def test_migracao_dos_tipos_antigos_preserva_o_que_estava_desligado() -> None:
    eventos = dos_tipos_antigos(["erro", "maquina_offline"])
    assert eventos[FALHA]["abrangencia"] == TODAS and eventos[FALHA]["email"] is True
    assert eventos[MAQUINA_INDISPONIVEL]["abrangencia"] == RECEBER
    assert eventos[CONCLUIDA]["abrangencia"] == NENHUMA and eventos[INTERVENCAO]["abrangencia"] == NENHUMA
    assert DISTRIBUICAO not in eventos  # nunca escolhida: vale o padrão


# --- destinatários -------------------------------------------------------------------------------------------------

def _o(evento: str = FALHA, **extra) -> Ocorrencia:
    return Ocorrencia("k", evento, "t", "x", AGORA, **{"automation_id": 7, **extra})


def _p(uid: int, gestor: bool = False, distribui: bool = False, email_destino: str | None = None, **escolhas: Escolha):
    base = escolhas_de(None, gestor, distribui)
    base.update(escolhas)
    return Pessoa(uid, f"p{uid}@x.invalid", gestor, distribui, base, email_destino)


def test_minhas_inclui_quem_pediu_e_quem_foi_apontado() -> None:
    pessoas = [_p(1), _p(2), _p(3)]
    o = _o(INTERVENCAO, solicitante=1, responsaveis=frozenset({3}))
    assert destinatarios(o, pessoas, todos) == [Destino(1, True, None), Destino(3, True, None)]


def test_email_vai_para_o_destino_escolhido() -> None:
    pessoas = [_p(1, email_destino="Outro@X.invalid", falha=Escolha(MINHAS, portal=True, email=True))]
    assert destinatarios(_o(solicitante=1), pessoas, todos) == [Destino(1, True, "outro@x.invalid")]


def test_distribuicao_so_para_quem_distribui_e_pode_na_automacao() -> None:
    o = _o(DISTRIBUICAO, distribuidor=1)
    pessoas = [_p(1, distribui=True), _p(2, distribui=True, distribuicao=Escolha(TODAS)), _p(3)]
    assert destinatarios(o, pessoas, todos) == [Destino(1, True, None), Destino(2, True, None)]
    assert destinatarios(o, pessoas, lambda p, acao, a: acao != "distribuir") == []


def test_infraestrutura_so_para_gestores_que_escolheram() -> None:
    o = Ocorrencia("k", MAQUINA_INDISPONIVEL, "t", "x", AGORA)
    pessoas = [_p(1, gestor=True), _p(2, gestor=True, maquina_indisponivel=Escolha(RECEBER)), _p(3)]
    assert destinatarios(o, pessoas, todos) == [Destino(2, True, None)]


def test_endereco_valido() -> None:
    assert endereco_valido(" Ana@Biason.invalid ") == "ana@biason.invalid"
    assert endereco_valido("sem-arroba") is None and endereco_valido("a@b") is None and endereco_valido(None) is None
