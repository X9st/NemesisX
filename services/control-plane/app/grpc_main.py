"""Standalone control-plane gRPC server for runner enrollment and sessions.

Enrollment listens on ``GRPC_PORT`` (default 7443) with server-side TLS only;
the returned ``control_plane_endpoint`` points at the mTLS listener on
``GRPC_PORT + 1`` (default 7444) where EstablishSession and UploadEvidence are
protected by mandatory client certificates.
"""

from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.core.pki import get_pki
from app.infra.db import get_sessionmaker
from app.infra.evidence_store import create_evidence_store
from app.infra.runner_grpc import start_control_plane_grpc
from app.infra.runner_hub import RunnerSessionHub

logger = logging.getLogger(__name__)


async def serve() -> None:
    settings = get_settings()
    pki = get_pki(
        settings.pki_dir,
        settings.runner_cert_ttl_days,
        tuple(settings.grpc_tls_extra_sans),
    )
    hub = RunnerSessionHub()
    evidence_store = create_evidence_store(settings)
    enrollment_port = settings.grpc_port
    mtls_port = settings.grpc_port + 1
    endpoints = await start_control_plane_grpc(
        session_factory=get_sessionmaker(),
        pki=pki,
        hub=hub,
        evidence_store=evidence_store,
        host=settings.grpc_host,
        enrollment_port=enrollment_port,
        mtls_port=mtls_port,
        advertise_host=settings.grpc_advertise_host or None,
    )
    logger.info(
        "control plane gRPC ready: enrollment=%s mtls=%s",
        endpoints.enrollment_address,
        endpoints.mtls_address,
    )

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signal_name in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signal_name, stop_event.set)
        except (NotImplementedError, RuntimeError):  # pragma: no cover - Windows
            pass
    try:
        await stop_event.wait()
    finally:
        await endpoints.stop(grace=2.0)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:  # pragma: no cover
        pass


if __name__ == "__main__":
    main()
