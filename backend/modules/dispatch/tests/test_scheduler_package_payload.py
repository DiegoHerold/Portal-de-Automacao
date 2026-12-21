"""A oferta não leva URL do pacote nem a entrada (Pacote D): só o pacote (id, sha256, tamanho) e o resumo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from modules.dispatch.application.use_cases.scheduler import _enrich_requirements, _execution_offer_payload
from modules.orchestration.application.dto import AutomationVersionSnapshotDTO, ExecutionOfferDTO, TaskExecutionDTO


def _versao(**mudar) -> AutomationVersionSnapshotDTO:
    campos = dict(
        automation_id=10, automation_key="certification.echo", automation_name="Certification Echo",
        automation_version_id=42, version="1.0.0", status="published", runtime_id="python-core", runtime_version="3.13",
        runtime_version_id="rtv_1", package_id="pkg_1", package_sha256="b" * 64, package_size_bytes=456,
        manifest={"automation": {"id": "certification.echo_do_manifesto"}}, execution_mode="background",
        timeout_seconds=300, resources={"cpu_units": 1, "memory_mb": 512, "disk_mb": 100}, required_capabilities=[],
        required_pools=["background"], exclusive_resources=[])
    return AutomationVersionSnapshotDTO(**{**campos, **mudar})


def test_oferta_leva_o_pacote_sem_url_e_o_resumo_da_entrada() -> None:
    now = datetime.now(UTC)
    offer = ExecutionOfferDTO(id="off_1", execution_attempt_id="att_1", agent_id="agt_1", agent_instance_id="agi_1",
                              status="pending", requirements_snapshot={}, offered_at=now, expires_at=now + timedelta(seconds=60))
    task = TaskExecutionDTO(id="task_1", execution_id="exe_1", automation_version_id=42, status="queued", priority=0,
                            parameters={"message": "hello"}, input={"parameters": {"message": "hello"}}, result=None,
                            retry_policy={}, timeout_policy={}, created_at=now)
    requirements = _enrich_requirements({"package": {"id": "pkg_1", "sha256": "a" * 64, "size_bytes": 123},
                                         "execution_mode": "background", "exclusive_resources": []}, _versao())

    payload = _execution_offer_payload(offer, task, requirements)

    assert payload["automation"] == {"id": "10", "key": "certification.echo", "name": "Certification Echo",
                                     "version": "1.0.0", "version_id": "42"}
    assert payload["package"] == {"id": "pkg_1", "sha256": "a" * 64, "size_bytes": 123}
    assert payload["input_summary"] == {"itens": 0}
    assert payload["expires_at"].endswith("Z")


def test_chave_da_automacao_sem_chave_no_catalogo_vem_do_manifesto() -> None:
    assert _enrich_requirements({}, _versao(automation_key=None))["automation_key"] == "certification.echo_do_manifesto"
    assert _enrich_requirements({}, _versao())["automation_key"] == "certification.echo"


def test_automacao_de_tela_nao_e_encerrada_por_memoria_e_a_declarada_e_so_a_memoria_livre() -> None:
    from modules.dispatch.application.use_cases.scheduler import _memoria_livre_pedida, _resource_requirements
    from modules.dispatch.domain.policies import memoria_da_versao

    assert memoria_da_versao("interactive", None) == memoria_da_versao("browser", None) == (16_384, 512)
    assert memoria_da_versao("interactive", 512) == (16_384, 512) and memoria_da_versao("interactive", 3072) == (16_384, 3072)
    assert memoria_da_versao("background", None) == (512, 512) and memoria_da_versao("background", 3072) == (3072, 3072)
    pedido = {"resource_requirements": {"cpu_units": 1, "memory_mb": 2048, "memory_free_mb": 512, "disk_mb": 100}}
    assert _resource_requirements(pedido) == {"cpu_units": 1, "memory_mb": 2048, "disk_mb": 100}  # o que vai na oferta
    assert _memoria_livre_pedida(pedido) == 512
    assert _memoria_livre_pedida({"resources": {"memory_mb": 1024}}) == 1024
