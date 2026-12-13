"""Self signed TLS: a local CA and one server certificate.

The CA key is thrown away right after signing and the CA is restricted to the
local names, so trusting `ca.pem` on the host cannot be abused for other sites.
"""

import ipaddress
import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from appkit_vault.files import PUBLIC_DIR, ensure_dir, write_atomic

logger = logging.getLogger(__name__)

LOCAL_NAMES = (
    "localhost",
    "127.0.0.1",
    "::1",
    "host.container.internal",
    "host.docker.internal",
)
# macOS rejects server certificates that are valid for longer than 825 days.
LIFETIME = timedelta(days=825)
RENEW_BEFORE = timedelta(days=30)


@dataclass(frozen=True)
class TlsFiles:
    ca: Path
    certificate: Path
    key: Path


def _general_name(host: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_address(host))
    except ValueError:
        return x509.DNSName(host)


def _constraint(host: str) -> x509.GeneralName:
    try:
        return x509.IPAddress(ipaddress.ip_network(host))
    except ValueError:
        return x509.DNSName(host)


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _key_usage(*, ca: bool) -> x509.KeyUsage:
    return x509.KeyUsage(
        digital_signature=not ca,
        content_commitment=False,
        key_encipherment=False,
        data_encipherment=False,
        key_agreement=False,
        key_cert_sign=ca,
        crl_sign=ca,
        encipher_only=False,
        decipher_only=False,
    )


def _builder(
    subject: str, issuer: str, key: ec.EllipticCurvePrivateKey
) -> x509.CertificateBuilder:
    now = datetime.now(UTC)
    return (
        x509.CertificateBuilder()
        .subject_name(_name(subject))
        .issuer_name(_name(issuer))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + LIFETIME)
    )


def _issue(hosts: list[str], files: TlsFiles) -> None:
    ca_key = ec.generate_private_key(ec.SECP256R1())
    ca_id = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())
    issuer = "appkit-vault local CA"
    ca = (
        _builder(issuer, issuer, ca_key)
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(_key_usage(ca=True), critical=True)
        .add_extension(
            x509.NameConstraints([_constraint(host) for host in hosts], None),
            critical=True,
        )
        .add_extension(ca_id, critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    key = ec.generate_private_key(ec.SECP256R1())
    certificate = (
        _builder("appkit-vault", issuer, key)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(_key_usage(ca=False), critical=True)
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(
            x509.SubjectAlternativeName([_general_name(host) for host in hosts]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_id),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    write_atomic(files.key, private)
    public = serialization.Encoding.PEM
    write_atomic(files.certificate, certificate.public_bytes(public))
    write_atomic(files.ca, ca.public_bytes(serialization.Encoding.PEM))


def _still_good(files: TlsFiles, hosts: list[str]) -> bool:
    if not all(path.is_file() for path in (files.ca, files.certificate, files.key)):
        return False
    certificate = x509.load_pem_x509_certificate(files.certificate.read_bytes())
    names = certificate.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    expires = certificate.not_valid_after_utc
    return expires - datetime.now(UTC) > RENEW_BEFORE and list(names) == [
        _general_name(host) for host in hosts
    ]


def ensure_tls(keys_dir: Path, certs_dir: Path, extra_hosts: Iterable[str]) -> TlsFiles:
    """Create or renew the certificates and publish `ca.pem` for consumers."""
    hosts = list(dict.fromkeys([*LOCAL_NAMES, *extra_hosts]))
    private = ensure_dir(keys_dir / "tls")
    files = TlsFiles(private / "ca.pem", private / "server.crt", private / "server.key")
    if not _still_good(files, hosts):
        _issue(hosts, files)
        logger.info("Created a new TLS certificate; consumers need the new ca.pem")
    ensure_dir(certs_dir, PUBLIC_DIR)
    public = certs_dir / "ca.pem"
    write_atomic(public, files.ca.read_bytes(), mode=0o644)
    return TlsFiles(public, files.certificate, files.key)
