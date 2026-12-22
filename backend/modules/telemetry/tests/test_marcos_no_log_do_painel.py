"""O log do Painel traz os marcos do trabalho (etapa e item concluídos, atenção) com o tom pronto para a cor."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from modules.telemetry.infrastructure.repositories.sqlalchemy_images import _como_log


def _evento(tipo: str, corpo: dict) -> SimpleNamespace:
    return SimpleNamespace(id="ev1", event_type="automation.event", payload={"type": tipo, "payload": corpo},
                           occurred_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc), level=None, message=None)


def test_etapa_concluida_vira_marco_com_o_nome_legivel() -> None:
    linha = _como_log(_evento("etapa.concluida", {"etapa": "baixar_guias", "situacao": "ok", "item": "e1"}), True,
                      com_marcos=True)
    assert linha is not None
    assert (linha["nivel"], linha["marco"], linha["situacao"], linha["item"]) == ("marco", "etapa.concluida", "ok", "e1")
    assert linha["texto"] == "Baixar guias concluída"


def test_item_com_erro_e_atencao_trazem_o_motivo() -> None:
    erro = _como_log(_evento("item.concluido", {"item": "e1", "situacao": "erro", "resumo": "CNPJ não encontrado"}),
                     True, com_marcos=True)
    atencao = _como_log(_evento("atencao", {"item": "e2", "motivo": "Senha expirada"}), True, com_marcos=True)
    assert erro is not None and atencao is not None
    assert (erro["situacao"], erro["texto"]) == ("erro", "Item com erro: CNPJ não encontrado")
    assert (atencao["situacao"], atencao["texto"]) == ("atencao", "Precisa de uma pessoa: Senha expirada")


def test_sem_pedir_os_marcos_o_log_continua_igual() -> None:
    assert _como_log(_evento("etapa.concluida", {"etapa": "x", "situacao": "ok"}), True) is None
    assert _como_log(_evento("etapa.iniciada", {"etapa": "x"}), True, com_marcos=True) is None
