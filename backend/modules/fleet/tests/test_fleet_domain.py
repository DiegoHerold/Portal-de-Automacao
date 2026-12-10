from __future__ import annotations

from datetime import datetime, timedelta

from modules.fleet.domain.agent import Agent, AgentAdministrativeStatus, AgentConnectivityStatus
from modules.fleet.domain.capability import AgentCapability, CapabilityStatus
from modules.fleet.domain.configuration import AgentConfiguration
from modules.fleet.domain.pool import AgentPool


def test_agent_uses_multidimensional_states() -> None:
    agent = Agent(id="agt_1", name="A1", hostname="host-a")

    agent.mark_connected(datetime.utcnow(), "1.0")
    agent.set_draining()

    assert agent.connectivity_status == AgentConnectivityStatus.ONLINE
    assert agent.administrative_status == AgentAdministrativeStatus.DRAINING


def test_capability_key_is_typed() -> None:
    capability = AgentCapability(
        key="browser.chrome",
        status=CapabilityStatus.AVAILABLE,
        observed_at=datetime.utcnow(),
        attributes={"interactive_required": True},
    )

    assert capability.key == "browser.chrome"
    assert not capability.is_expired(datetime.utcnow())


def test_pool_available_capacity_is_derived() -> None:
    pool = AgentPool(
        agent_id="agt_1",
        pool_type="background",
        recommended_total=3,
        administrator_total=2,
        effective_total=2,
        used=1,
        reserved=1,
        observed_at=datetime.utcnow(),
    )

    assert pool.available == 0


def test_configuration_separates_admin_policy_from_observed_capacity() -> None:
    configuration = AgentConfiguration(agent_id="agt_1", administrator_pool_limits={"background": 1})

    assert configuration.administrator_pool_limits["background"] == 1
    assert configuration.heartbeat_interval_seconds == 30


# --------------------------------------------------------------------------- Fase 4: implantação


def test_etapa_atual_da_implantacao() -> None:
    from modules.fleet.domain.implantacao import etapa_atual

    def etapas(**situacoes: str) -> list[dict[str, str]]:
        return [{"etapa": e, "situacao": s} for e, s in situacoes.items()]

    assert etapa_atual(etapas(diagnostico="concluida", download="em_andamento", integridade="pendente")) == "download"
    assert etapa_atual(etapas(diagnostico="concluida", testes="falhou", registro="pendente")) == "testes"
    assert etapa_atual(etapas(configuracao="aguardando", diagnostico="concluida")) == "configuracao"
    assert etapa_atual(etapas(diagnostico="concluida", download="reaproveitada", disponivel="concluida")) == "disponivel"
    assert etapa_atual(etapas(diagnostico="pendente")) is None
    assert etapa_atual([]) is None


def test_andamento_da_fase_4_na_distribuicao() -> None:
    from modules.fleet.domain import distribuicao as d

    assert d.TESTANDO in d.OCUPAM_VAGA and d.AGUARDANDO_CONFIGURACAO not in d.OCUPAM_VAGA
    assert d.AGUARDANDO_CONFIGURACAO in d.ABERTOS and d.AGUARDANDO_CONFIGURACAO in d.NA_MAQUINA
    assert d.situacao([d.PRONTA, d.AGUARDANDO_CONFIGURACAO], cancelada=False) == d.EM_ANDAMENTO
    motivos = [{"requisito": "configuracao:pasta", "detalhe": "Sem valor."}]
    assert d.mudanca_pelo_andamento({"state": "aguardando_configuracao", "motivos": motivos})["motivos"] == motivos
    assert d.mudanca_pelo_andamento({"state": "testando", "etapa": "testes"})["estado"] == d.TESTANDO
    falhou = d.mudanca_pelo_andamento({"state": "falhou", "error_code": "READINESS_FAILED"})
    assert falhou["erro"] == "A versão foi reprovada nos testes de prontidão da máquina (READINESS_FAILED)."
    assert d.mudanca_pelo_andamento({"state": "aplicando"}) is None
    assert d.etapa_do_andamento({"etapa": "testes"}) == "testes" and d.etapa_do_andamento({"etapa": "x"}) is None
