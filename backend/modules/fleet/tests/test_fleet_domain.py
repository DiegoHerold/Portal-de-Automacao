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
