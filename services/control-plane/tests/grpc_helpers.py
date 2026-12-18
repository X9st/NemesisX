"""Helpers for gRPC mTLS tests: CSR generation, enrollment, secure channels."""

from __future__ import annotations

from typing import Any

import grpc
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.gen.runner.v1 import runner_pb2, runner_pb2_grpc


def generate_key_and_csr(common_name: str = "runner") -> tuple[str, str]:
    """Return (private_key_pem, csr_pem) for a fresh P-256 identity."""
    key = ec.generate_private_key(ec.SECP256R1())
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)]))
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    csr_pem = csr.public_bytes(serialization.Encoding.PEM).decode("ascii")
    return key_pem, csr_pem


def ssl_credentials(
    ca_pem: str, *, cert_pem: str | None = None, key_pem: str | None = None
) -> grpc.ChannelCredentials:
    """Build TLS channel credentials (optionally with a client certificate)."""
    return grpc.ssl_channel_credentials(
        root_certificates=ca_pem.encode("ascii"),
        private_key=key_pem.encode("ascii") if key_pem else None,
        certificate_chain=cert_pem.encode("ascii") if cert_pem else None,
    )


async def enroll_runner(
    enrollment_address: str,
    ca_pem: str,
    bootstrap_token: str,
    *,
    runner_name: str = "py-runner",
    labels: dict[str, str] | None = None,
    agent_version: str = "pytest",
) -> tuple[str, str, str, Any]:
    """Run EnrollRunner and return (runner_id, client_cert_pem, key_pem, response)."""
    key_pem, csr_pem = generate_key_and_csr(runner_name)
    async with grpc.aio.secure_channel(
        enrollment_address, ssl_credentials(ca_pem)
    ) as channel:
        stub = runner_pb2_grpc.RunnerControlServiceStub(channel)
        response = await stub.EnrollRunner(
            runner_pb2.EnrollRunnerRequest(
                bootstrap_token=bootstrap_token,
                runner_name=runner_name,
                labels=labels or {},
                csr_pem=csr_pem,
                agent_version=agent_version,
            )
        )
    return str(response.runner_id), str(response.client_cert_pem), key_pem, response
