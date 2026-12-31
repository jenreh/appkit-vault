"""Shared helpers: a fake GitHub, a fake clock, a passkey device and logins."""

import os
import stat
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx2
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from fido2.cose import ES256
from fido2.utils import sha256, websafe_encode
from fido2.webauthn import (
    AttestationObject,
    AttestedCredentialData,
    AuthenticatorData,
    CollectedClientData,
)
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from appkit_vault.config import VaultSettings
from appkit_vault.factory import create_app

BASE_URL = "https://localhost:8443"
LOOPBACK = ("127.0.0.1", 50000)
GITHUB_DEVICE_CODE = "gh-upstream-device-code"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


class FakeClock:
    def __init__(self, now: float = 1_800_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeIdp:
    """Answers the upstream calls of GitHub."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.login = "octocat"
        self.user_id = 583231
        self.email = "octocat@example.com"
        self.expires_in = 900
        self.poll_errors: list[str] = []
        self.down = False
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.client = httpx2.Client(transport=httpx2.MockTransport(self.handle))

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        url = str(request.url)
        path = request.url.path
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.requests.append((url, form))
        if self.down:
            return httpx2.Response(502, text="Bad gateway")
        if url == "https://github.com/login/device/code":
            return httpx2.Response(
                200,
                json={
                    "device_code": GITHUB_DEVICE_CODE,
                    "user_code": "WDJB-MJHT",
                    "verification_uri": "https://github.com/login/device",
                    "expires_in": self.expires_in,
                    "interval": 5,
                },
            )
        if url == "https://github.com/login/oauth/access_token":
            if self.poll_errors:
                return httpx2.Response(200, json={"error": self.poll_errors.pop(0)})
            return httpx2.Response(200, json={"access_token": "gho_upstream_token"})
        if path == "/user":
            return httpx2.Response(200, json={"id": self.user_id, "login": self.login})
        if path == "/user/emails":
            return httpx2.Response(
                200,
                json=[{"email": self.email, "primary": True, "verified": True}],
            )
        return httpx2.Response(404)


class PasskeyDevice:
    """A software authenticator with one passkey, plus the browser around it.

    The attributes are what a test changes to get a response the vault refuses.
    """

    def __init__(self, origin: str = BASE_URL) -> None:
        self.origin = origin
        self.verified = True
        self.cross_origin = False
        self.counter = 0
        self.credential_id = os.urandom(32)
        self.key = ec.generate_private_key(ec.SECP256R1())

    def create(self, options: dict[str, Any]) -> dict[str, Any]:
        """The answer of `navigator.credentials.create()` as JSON."""
        client_data = self._client_data("webauthn.create", options)
        credential = AttestedCredentialData.create(
            bytes(16),
            self.credential_id,
            ES256.from_cryptography_key(self.key.public_key()),
        )
        flags = self._flags() | AuthenticatorData.FLAG.AT
        auth_data = self._auth_data(options["rp"]["id"], flags, credential)
        return self._answer(
            clientDataJSON=client_data,
            attestationObject=AttestationObject.create("none", auth_data, {}),
        )

    def get(self, options: dict[str, Any]) -> dict[str, Any]:
        """The answer of `navigator.credentials.get()` as JSON."""
        client_data = self._client_data("webauthn.get", options)
        auth_data = self._auth_data(options["rpId"], self._flags())
        signature = self.key.sign(
            auth_data + client_data.hash, ec.ECDSA(hashes.SHA256())
        )
        return self._answer(
            clientDataJSON=client_data,
            authenticatorData=auth_data,
            signature=signature,
        )

    def _client_data(self, kind: str, options: dict[str, Any]) -> CollectedClientData:
        return CollectedClientData.create(
            kind, options["challenge"], self.origin, cross_origin=self.cross_origin
        )

    def _flags(self) -> AuthenticatorData.FLAG:
        flags = AuthenticatorData.FLAG.UP
        return flags | AuthenticatorData.FLAG.UV if self.verified else flags

    def _auth_data(
        self, rp_id: str, flags: AuthenticatorData.FLAG, credential: bytes = b""
    ) -> AuthenticatorData:
        return AuthenticatorData.create(
            sha256(rp_id.encode()), flags, self.counter, credential
        )

    def _answer(self, **response: bytes) -> dict[str, Any]:
        credential_id = websafe_encode(self.credential_id)
        return {
            "id": credential_id,
            "rawId": credential_id,
            "type": "public-key",
            "clientExtensionResults": {},
            "response": {key: websafe_encode(value) for key, value in response.items()},
        }


def make_settings(tmp_path: Path, **overrides: Any) -> VaultSettings:
    values: dict[str, Any] = {
        "data_dir": tmp_path / "data",
        "keys_dir": tmp_path / "keys",
        "certs_dir": tmp_path / "certs",
        "github_client_id": "gh-client",
    }
    values.update(overrides)
    return VaultSettings(**values)


def stored_bytes(settings: VaultSettings) -> bytes:
    """Everything the database of the vault holds."""
    if isinstance(settings.database_source, Path):
        return b"".join(path.read_bytes() for path in settings.data_dir.iterdir())
    return _dump_schema(settings.database_source).encode()


def _dump_schema(url: str) -> str:
    """Every row of the vault on PostgreSQL as text; bytes also decoded."""
    engine = create_engine(url, poolclass=NullPool)
    rows: list[str] = []
    with engine.connect() as connection:
        tables = connection.exec_driver_sql(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'vault'"
        )
        for table in tables.scalars().all():
            for row in connection.exec_driver_sql(f'SELECT * FROM vault."{table}"'):  # noqa: S608
                rows.extend(
                    value.decode("latin-1") if isinstance(value, bytes) else str(value)
                    for value in row
                )
    return "\n".join(rows)


class Vault:
    """One vault app with its fake identity provider and clock."""

    def __init__(self, tmp_path: Path, **overrides: Any) -> None:
        self.clock = FakeClock()
        self.idp = FakeIdp(self.clock)
        self.settings = make_settings(tmp_path, **overrides)
        self.app = create_app(
            self.settings, http_client=self.idp.client, clock=self.clock
        )
        self.client = self.new_client()

    def new_client(self, client: tuple[str, int] = LOOPBACK) -> TestClient:
        return TestClient(
            self.app, base_url=BASE_URL, client=client, follow_redirects=False
        )

    def start_device(self) -> dict[str, Any]:
        response = self.client.post("/auth/device")
        assert response.status_code == 200, response.text
        return response.json()

    def poll(self, device_code: str) -> httpx2.Response:
        self.clock.advance(10)
        return self.client.post(
            "/auth/token",
            data={"grant_type": DEVICE_GRANT, "device_code": device_code},
        )

    def login(self) -> dict[str, Any]:
        response = self.poll(self.start_device()["device_code"])
        assert response.status_code == 200, response.text
        return response.json()

    def auth_header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.login()['access_token']}"}


def has_mode(path: Path, mode: int) -> bool:
    """POSIX permission bits; on Windows the profile's ACL keeps files private."""
    return sys.platform == "win32" or stat.S_IMODE(path.stat().st_mode) == mode
