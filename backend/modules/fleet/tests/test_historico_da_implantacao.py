"""O histórico da máquina na distribuição, etapa por etapa (21/12/2026)."""

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta

from modules.fleet.domain import distribuicao as d
from modules.fleet.domain.historico_da_implantacao import com_estado, com_etapa, com_relatorio

T0 = datetime(2026, 12, 21, 11, 51, tzinfo=UTC)
ESPERA = "Esperando os dados: o Portal restaura e valida nesta máquina."


def _em(segundos: int) -> datetime:
    return T0 + timedelta(seconds=segundos)


def _enviada() -> list:
    return com_estado(com_estado([], d.NA_FILA, T0), d.ENVIADA, _em(1))


def _relatorio(situacao: str = "em_andamento", testes: dict | None = None, **etapas) -> dict:
    return {"situacao": situacao, "testes": testes, "etapas": [
        {"etapa": e, **(etapas[e] if isinstance(etapas.get(e), dict) else {"situacao": etapas.get(e, "pendente")})}
        for e in d.ETAPAS]}


def _resumo(historico: list) -> list[tuple]:
    return [(h.get("etapa") or h["estado"], h.get("situacao")) for h in historico]


def test_preparando_vira_uma_linha_por_etapa_com_duracao_e_detalhe() -> None:
    h = _enviada()
    for n, etapa in enumerate(("download", "ambiente", "pre_instalacao", "dependencias")):
        h = com_etapa(h, etapa, _em(2 + n))
    assert _resumo(h)[2:] == [("download", "concluida"), ("ambiente", "concluida"), ("pre_instalacao", "concluida"),
                              ("dependencias", "em_andamento")]
    antes = copy.deepcopy(h)
    novo = com_relatorio(h, _relatorio(
        diagnostico="pulada", integridade={"situacao": "concluida", "duracao_ms": 900},
        download={"situacao": "concluida", "duracao_ms": 68000, "tentativas": 2,
                  "detalhe": "18874368 bytes recebidos e assinatura conferida"},
        ambiente={"situacao": "concluida", "duracao_ms": 1200},
        pre_instalacao={"situacao": "reaproveitada", "detalhe": "Python 3.12.10 já estava na máquina"},
        dependencias={"situacao": "concluida", "duracao_ms": 41000, "detalhe": "venv montado"}), _em(60))
    assert h == antes  # nunca muda a lista recebida (o ORM não veria a mudança)
    # A integridade, que só veio no relatório, entra no lugar dela.
    assert [e for e, _ in _resumo(novo)[2:]] == ["download", "integridade", "ambiente", "pre_instalacao", "dependencias"]
    assert (novo[2]["detalhe"], novo[2]["duracao_ms"]) == ("18,0 MB recebidos e assinatura conferida (2 tentativas)", 68000)
    assert (novo[5]["situacao"], novo[5]["detalhe"]) == ("reaproveitada", "Python 3.12.10 já estava na máquina")
    assert (novo[6]["situacao"], novo[6]["duracao_ms"]) == ("concluida", 41000)
    assert [x["em"] for x in novo] == sorted(x["em"] for x in novo)


def test_a_espera_pelos_dados_nao_se_repete_a_cada_volta() -> None:
    h = _enviada()
    pronto = {"situacao": "concluida", "duracao_ms": 10}
    for volta in range(20):
        for etapa in ("diagnostico", "integridade", "dependencias", "configuracao"):
            h = com_etapa(h, etapa, _em(10 * volta))
        h = com_relatorio(h, _relatorio(diagnostico=pronto, integridade=pronto, dependencias=pronto,
                                        configuracao="em_andamento"), _em(10 * volta + 1))
        h = com_estado(h, d.AGUARDANDO_CONFIGURACAO, _em(10 * volta + 2), ESPERA)
        h = com_relatorio(h, _relatorio("aguardando_configuracao", diagnostico=pronto, integridade=pronto,
                                        dependencias=pronto, configuracao={"situacao": "aguardando", "detalhe": "x"}),
                          _em(10 * volta + 3))
    assert _resumo(h) == [("na_fila", None), ("enviada", None), ("diagnostico", "concluida"),
                          ("integridade", "concluida"), ("dependencias", "concluida"), ("aguardando_configuracao", None)]
    # Chegaram os dados: a configuração e os testes aparecem depois da espera; o que já estava pronto não volta.
    for etapa in ("diagnostico", "integridade", "configuracao", "testes"):
        h = com_etapa(h, etapa, _em(300))
    assert _resumo(h)[6:] == [("configuracao", "concluida"), ("testes", "em_andamento")]
    # Outra espera (outro motivo) é outra linha.
    h = com_estado(h, d.AGUARDANDO_CONFIGURACAO, _em(301), "Aguardando a configuração: pasta.")
    h = com_etapa(h, "testes", _em(302))
    assert _resumo(h)[-2:] == [("aguardando_configuracao", None), ("testes", "em_andamento")]


def test_os_testes_reprovados_aparecem_mesmo_com_o_relatorio_depois_do_fim() -> None:
    testes = {"aplicavel": True, "itens": [
        {"chave": "a", "nome": "Python", "obrigatorio": True, "situacao": "aprovado"},
        {"chave": "b", "nome": "Pasta de saída", "obrigatorio": False, "situacao": "nao_verificavel"},
        {"chave": "c", "nome": "Excel abre", "obrigatorio": True, "situacao": "reprovado", "erro": "não respondeu em 30 s"}]}
    h = com_etapa(_enviada(), "testes", _em(5))
    h = com_estado(h, d.FALHOU, _em(65), "A versão foi reprovada.")
    final = _relatorio("reprovada", testes, configuracao="em_andamento")
    final["etapas"][7] = {"etapa": "testes", "situacao": "falhou", "duracao_ms": 60000,
                          "detalhe": "1 de 2 obrigatórios não aprovados"}
    h = com_relatorio(h, final, _em(66), encerrada=True)
    assert _resumo(h)[2:] == [("testes", "falhou"), ("falhou", None)]  # encerrada: não abre a configuração
    assert h[2]["itens"] == ["Excel abre: não respondeu em 30 s",
                             "Pasta de saída (opcional): não deu para conferir nesta máquina"]
    assert com_relatorio(h, final, _em(70), encerrada=True) == h


def test_a_etapa_que_espera_diz_o_que_espera_e_segue_na_mesma_linha() -> None:
    h = com_etapa(_enviada(), "testes", _em(5))
    motivo = "esperando a máquina ficar livre: há automação rodando"
    espera = _relatorio()
    espera["etapas"][7] = {"etapa": "testes", "situacao": "aguardando", "detalhe": motivo}
    h = com_relatorio(h, espera, _em(6))
    assert (h[-1]["situacao"], h[-1]["detalhe"]) == ("aguardando", motivo)
    assert com_relatorio(h, espera, _em(30)) == h
    h = com_estado(h, d.PRONTA, _em(90))
    assert _resumo(h)[2:] == [("testes", "concluida"), ("pronta", None)]


def test_tentar_de_novo_recomeca_as_etapas_e_a_falha_guarda_o_fim_da_causa() -> None:
    h = com_etapa(_enviada(), "dependencias", _em(5))
    falha = _relatorio("falhou", dependencias={"situacao": "falhou", "detalhe": "inicio " + "x" * 900 + " a causa no fim"})
    h = com_estado(h, d.FALHOU, _em(6), "Falhou.")
    h = com_relatorio(h, falha, _em(7), encerrada=True)
    detalhe = h[2]["detalhe"]
    assert len(detalhe) <= 500 and detalhe.startswith("inicio") and detalhe.endswith("a causa no fim")
    h = com_estado(com_estado(h, d.NA_FILA, _em(8), "Tentar de novo."), d.ENVIADA, _em(9))
    h = com_etapa(h, "dependencias", _em(10))
    assert _resumo(h)[-2:] == [("enviada", None), ("dependencias", "em_andamento")]


def test_nao_atende_e_etapa_desconhecida() -> None:
    h = com_etapa(_enviada(), "diagnostico", _em(2))
    h = com_estado(h, d.NAO_ATENDE, _em(3), "Não atende: excel >=16")
    h = com_relatorio(h, _relatorio("nao_atende", diagnostico={"situacao": "falhou", "detalhe": "falta: excel"}), _em(4),
                      encerrada=True)
    assert _resumo(h)[2:] == [("nao_atende", None)]
    assert com_etapa(h, "inventada", _em(5)) == h == com_etapa(h, "disponivel", _em(5))
