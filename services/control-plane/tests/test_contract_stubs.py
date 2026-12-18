"""Contract assertions against the generated Runner gRPC bindings."""

from __future__ import annotations

REQUIRED_RPC_NAMES = frozenset({"EnrollRunner", "EstablishSession", "UploadEvidence"})


def test_runner_service_full_name_is_pinned() -> None:
    from app.infra.contract_stubs import RUNNER_SERVICE_FULL_NAME

    assert RUNNER_SERVICE_FULL_NAME == "nemesisx.runner.v1.RunnerControlService"


def test_runner_rpc_names_include_required_rpcs() -> None:
    from app.infra.contract_stubs import RUNNER_RPC_NAMES

    assert isinstance(RUNNER_RPC_NAMES, tuple)
    missing = REQUIRED_RPC_NAMES - set(RUNNER_RPC_NAMES)
    assert not missing, f"generated contract is missing RPCs: {sorted(missing)}"
