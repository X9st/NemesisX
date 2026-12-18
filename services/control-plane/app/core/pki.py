"""Control plane PKI: root CA, gRPC server certificate and runner client certs.

All keys are ECDSA P-256. The CA and the gRPC server keypair are persisted in
``settings.pki_dir``; runner certificates are signed from the CSR carried by
the one-time bootstrap enrollment and never require the runner's private key
to leave the node.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path

import grpc
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


@dataclass(frozen=True, slots=True)
class IssuedCert:
    """Signed client certificate with expiration and SHA-256 fingerprint."""

    cert_pem: str
    expires_at_ms: int
    fingerprint_sha256: str


class ControlPlanePKI:
    """Manages the control plane root CA and issues runner certificates."""

    def __init__(self, pki_dir: str, runner_cert_ttl_days: int = 30) -> None:
        self._dir = Path(pki_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._ttl = timedelta(days=runner_cert_ttl_days)
        self._ca_cert: x509.Certificate
        self._ca_key: ec.EllipticCurvePrivateKey
        self._ca_cert_pem: bytes
        self._server_cert_pem: bytes
        self._server_key_pem: bytes
        self._load_or_create_ca()
        self._load_or_create_server_cert()

    # -- public properties ------------------------------------------------
    @property
    def ca_cert_pem(self) -> str:
        return self._ca_cert_pem.decode("ascii")

    @property
    def ca_cert_path(self) -> Path:
        return self._dir / "control-plane-ca.crt"

    # -- CA lifecycle -----------------------------------------------------
    def _load_or_create_ca(self) -> None:
        cert_path = self._dir / "control-plane-ca.crt"
        key_path = self._dir / "control-plane-ca.key"
        if cert_path.exists() and key_path.exists():
            cert_pem = cert_path.read_bytes()
            key_pem = key_path.read_bytes()
            cert = x509.load_pem_x509_certificate(cert_pem)
            key = serialization.load_pem_private_key(key_pem, password=None)
            if isinstance(key, ec.EllipticCurvePrivateKey):
                self._ca_cert = cert
                self._ca_key = key
                self._ca_cert_pem = cert_pem
                return

        key = ec.generate_private_key(ec.SECP256R1())
        now = datetime.now(UTC)
        name = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NemesisX"),
                x509.NameAttribute(NameOID.COMMON_NAME, "NemesisX Control Plane Root CA"),
            ]
        )
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=True,
                    crl_sign=True,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .sign(key, hashes.SHA256())
        )
        cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cert_path.write_bytes(cert_pem)
        key_path.write_bytes(key_pem)
        try:
            key_path.chmod(0o600)
        except OSError:  # pragma: no cover - Windows ACLs
            pass
        self._ca_cert = cert
        self._ca_key = key
        self._ca_cert_pem = cert_pem

    # -- gRPC server certificate -----------------------------------------
    def _load_or_create_server_cert(self) -> None:
        cert_path = self._dir / "grpc-server.crt"
        key_path = self._dir / "grpc-server.key"
        now = datetime.now(UTC)
        if cert_path.exists() and key_path.exists():
            cert_pem = cert_path.read_bytes()
            key_pem = key_path.read_bytes()
            try:
                cert = x509.load_pem_x509_certificate(cert_pem)
                if cert.not_valid_after_utc > now + timedelta(days=1):
                    self._server_cert_pem = cert_pem
                    self._server_key_pem = key_pem
                    return
            except ValueError:
                pass

        key = ec.generate_private_key(ec.SECP256R1())
        name = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NemesisX"),
                x509.NameAttribute(NameOID.COMMON_NAME, "nemesisx-control-plane"),
            ]
        )
        san = x509.SubjectAlternativeName(
            [
                x509.DNSName("localhost"),
                x509.DNSName("nemesisx-control-plane"),
                x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                x509.IPAddress(ipaddress.ip_address("::1")),
            ]
        )
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(self._ca_cert.subject)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(hours=1))
            .not_valid_after(now + timedelta(days=825))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=True,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(san, critical=False)
            .sign(self._ca_key, hashes.SHA256())
        )
        self._server_cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        self._server_key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cert_path.write_bytes(self._server_cert_pem)
        key_path.write_bytes(self._server_key_pem)
        try:
            key_path.chmod(0o600)
        except OSError:  # pragma: no cover
            pass

    # -- runner certificate issuance -------------------------------------
    def sign_runner_csr(self, csr_pem: str, runner_id: str) -> IssuedCert:
        """Validate a runner CSR and issue a client-auth certificate."""
        try:
            csr = x509.load_pem_x509_csr(csr_pem.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise ValueError("invalid PEM certificate signing request") from exc
        if not csr.is_signature_valid:
            raise ValueError("CSR signature is invalid")
        public_key = csr.public_key()
        if not isinstance(public_key, (ec.EllipticCurvePublicKey, rsa.RSAPublicKey)):
            raise ValueError("unsupported CSR public key type")

        now = datetime.now(UTC)
        subject = x509.Name(
            [
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "NemesisX Runner"),
                x509.NameAttribute(NameOID.COMMON_NAME, runner_id),
            ]
        )
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(self._ca_cert.subject)
            .public_key(public_key)
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(minutes=5))
            .not_valid_after(now + self._ttl)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    content_commitment=False,
                    key_encipherment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False
            )
            .sign(self._ca_key, hashes.SHA256())
        )
        cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("ascii")
        expires_ms = int(cert.not_valid_after_utc.timestamp() * 1000)
        return IssuedCert(
            cert_pem=cert_pem,
            expires_at_ms=expires_ms,
            fingerprint_sha256=cert.fingerprint(hashes.SHA256()).hex(),
        )

    # -- gRPC transport credentials --------------------------------------
    def server_credentials(self, *, require_client_auth: bool = False) -> grpc.ServerCredentials:
        """TLS server credentials.

        The enrollment listener uses ``require_client_auth=False`` because the
        runner has no certificate yet; the session/upload listener uses
        ``require_client_auth=True`` so mTLS is enforced by the TLS stack.
        """
        if require_client_auth:
            return grpc.ssl_server_credentials(
                [(self._server_key_pem, self._server_cert_pem)],
                root_certificates=self._ca_cert_pem,
                require_client_auth=True,
            )
        return grpc.ssl_server_credentials(
            [(self._server_key_pem, self._server_cert_pem)],
            root_certificates=None,
            require_client_auth=False,
        )


@lru_cache(maxsize=4)
def get_pki(pki_dir: str, runner_cert_ttl_days: int = 30) -> ControlPlanePKI:
    """Return a cached PKI instance for the given directory."""
    return ControlPlanePKI(pki_dir, runner_cert_ttl_days)
