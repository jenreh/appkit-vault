"""The vault must only answer the local machine and its compose network."""

from pathlib import Path

import pytest
from vault_testkit import Vault


@pytest.mark.parametrize(
    "host",
    [
        "localhost:8443",
        "127.0.0.1:8443",
        "[::1]:8443",
        "host.container.internal:8443",
        "host.docker.internal",
        "host.containers.internal:8443",
    ],
)
def test_local_hosts(vault: Vault, host: str) -> None:
    assert vault.client.get("/healthz", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize(
    "host",
    [
        "evil.example",
        "evil.example:8443",
        "localhost.evil.example",
        "vault",
        "host.container.internal.evil.example",
        "192.168.1.10:8443",
        "",
    ],
)
def test_foreign_host_is_refused(vault: Vault, host: str) -> None:
    assert vault.client.get("/healthz", headers={"Host": host}).status_code == 403


def test_extra_allowed_host(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_hosts="my-vault, other")

    response = vault.client.get("/healthz", headers={"Host": "my-vault:8443"})

    assert response.status_code == 200


def test_extra_ipv6_host_matches_its_host_header(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_hosts="fd00::1")

    response = vault.client.get("/healthz", headers={"Host": "[fd00::1]:8443"})

    assert response.status_code == 200


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "::1",
        "10.1.2.3",
        "172.18.0.5",
        "192.168.65.1",
        "169.254.1.1",
        "fd00::1",
        "fe80::1",
        "::ffff:172.17.0.1",
    ],
)
def test_private_clients(vault: Vault, address: str) -> None:
    client = vault.new_client((address, 1234))

    assert client.get("/healthz").status_code == 200


@pytest.mark.parametrize(
    "address", ["8.8.8.8", "203.0.113.9", "2001:4860::8888", "::ffff:8.8.8.8", "x"]
)
def test_public_clients_are_refused(vault: Vault, address: str) -> None:
    client = vault.new_client((address, 1234))

    assert client.get("/healthz").status_code == 403


def test_forwarded_headers_are_ignored(vault: Vault) -> None:
    client = vault.new_client(("8.8.8.8", 1234))

    response = client.get("/healthz", headers={"X-Forwarded-For": "127.0.0.1"})

    assert response.status_code == 403


@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_cross_origin_writes_are_refused(vault: Vault, origin: str) -> None:
    response = vault.client.post(
        "/auth/device", data={"idp": "github"}, headers={"Origin": origin}
    )

    assert response.status_code == 403


def test_same_origin_writes_are_allowed(vault: Vault) -> None:
    response = vault.client.post(
        "/auth/device",
        data={"idp": "github"},
        headers={"Origin": "https://localhost:8443"},
    )

    assert response.status_code == 200


def test_security_headers(vault: Vault) -> None:
    response = vault.client.get("/healthz")

    assert response.headers["X-Frame-Options"] == "DENY"
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Content-Security-Policy"].startswith("default-src 'self'")


def test_healthz_carries_no_data(vault: Vault) -> None:
    assert vault.client.get("/healthz").json() == {"status": "ok"}


def test_no_api_docs(vault: Vault) -> None:
    assert vault.client.get("/docs").status_code == 404
    assert vault.client.get("/openapi.json").status_code == 404
