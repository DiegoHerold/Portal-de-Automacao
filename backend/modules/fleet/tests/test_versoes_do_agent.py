"""Regras dos anéis do Portal Biason (Fase 4): alvo de cada anel, promoção em 24 h, piso e o estado desejado no
formato do contrato."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from modules.fleet.domain import versoes_do_agent as v
from modules.shared.infrastructure.contracts import validate_document

AGORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def _andamento(versao: str, *, horas: float = 1, promovida: bool = False, pausada: bool = False) -> v.AndamentoDaVersao:
    desde = AGORA - timedelta(hours=horas)
    return v.AndamentoDaVersao(versao=versao, vista_em=desde, piloto_desde=desde,
                               promovida_em=desde + timedelta(hours=24) if promovida else None,
                               pausada_em=AGORA if pausada else None, motivo_da_pausa="voltou" if pausada else None)


def test_piloto_recebe_a_maior_nao_pausada_e_estavel_a_maior_promovida() -> None:
    andamentos = {"0.2.0": _andamento("0.2.0", promovida=True), "0.3.0": _andamento("0.3.0"),
                  "0.10.0": _andamento("0.10.0")}
    assert v.alvos(["0.2.0", "0.3.0", "0.10.0"], andamentos) == {"piloto": "0.10.0", "estavel": "0.2.0"}

    # A 0.10 voltou numa máquina: pausada, sai do piloto (o anel volta para a anterior).
    andamentos["0.10.0"] = _andamento("0.10.0", pausada=True)
    assert v.alvos(["0.2.0", "0.3.0", "0.10.0"], andamentos) == {"piloto": "0.3.0", "estavel": "0.2.0"}

    # Versão que não vale (fora da lista de válidas) ou que o Portal ainda não registrou não entra.
    assert v.alvos(["0.2.0"], andamentos) == {"piloto": "0.2.0", "estavel": "0.2.0"}
    assert v.alvos(["0.4.0"], andamentos) == {"piloto": None, "estavel": None}

    # A promovida também pode ser pausada: o estável volta para a promovida anterior (ou nenhuma).
    andamentos["0.2.0"] = _andamento("0.2.0", promovida=True, pausada=True)
    assert v.alvos(["0.2.0", "0.3.0"], andamentos) == {"piloto": "0.3.0", "estavel": None}


def test_promocao_automatica_so_depois_de_24_h_com_uma_maquina_nela_e_sem_pausa() -> None:
    assert v.pronta_para_promover(_andamento("0.3.0", horas=24), AGORA, maquinas_nela=1)
    assert not v.pronta_para_promover(_andamento("0.3.0", horas=23.9), AGORA, maquinas_nela=1)
    assert not v.pronta_para_promover(_andamento("0.3.0", horas=48), AGORA, maquinas_nela=0)  # ninguém testou
    assert not v.pronta_para_promover(_andamento("0.3.0", horas=48, pausada=True), AGORA, maquinas_nela=3)
    assert not v.pronta_para_promover(_andamento("0.3.0", horas=48, promovida=True), AGORA, maquinas_nela=3)


def test_piso_e_a_maior_versao_minima_entre_as_validas() -> None:
    assert v.piso([]) == "0.0.0"
    versoes = [v.VersaoNoProjeto("0.3.0", versao_minima="0.2.0"), v.VersaoNoProjeto("0.4.0", versao_minima="0.10.0"),
               v.VersaoNoProjeto("0.9.0", recusa="HASH_DIFERENTE", versao_minima="0.9.0")]
    assert v.piso(versoes) == "0.10.0"


def test_sem_alvo_a_maquina_fica_na_versao_que_tem() -> None:
    assert v.versao_desejada("0.3.0", "0.2.0") == "0.3.0"
    assert v.versao_desejada(None, "0.2.0") == "0.2.0"
    assert v.versao_desejada(None, None) is None


def test_estado_desejado_no_formato_do_contrato() -> None:
    horario = {"dias": [1, 2, 3, 4, 5], "inicio": "07:00", "fim": "19:00"}
    for tipo, esperado in (("dedicada", None), ("pc_funcionario", {"days": [1, 2, 3, 4, 5], "start": "07:00", "end": "19:00"})):
        documento = v.documento_do_estado_desejado(machine_id="mch_abc123", tipo=tipo, anel="piloto", versao="0.3.0",
                                                   minimo="0.2.0", horario=horario, simultaneas=2)
        assert documento["person_hours"] == esperado
        completo = {**documento, "revision": 3, "issued_at": "2026-11-30T12:00:00Z"}
        assert validate_document("desired-state/v1/desired-state.schema.json", completo) is None


def test_item_do_agent_no_andamento() -> None:
    andamento = {"items": [{"kind": "automation", "key": "x", "version": "1.0.0", "state": "ok", "since": "2026-11-30T12:00:00Z"},
                           {"kind": "agent", "key": "portal-biason", "version": "0.3.0", "state": "voltou_para_anterior",
                            "since": "2026-11-30T12:00:00Z", "error_code": "NUCLEO_CAIU"}]}
    assert v.item_do_agent(andamento)["state"] == "voltou_para_anterior"
    assert v.item_do_agent(None) is None and v.item_do_agent({"items": []}) is None
