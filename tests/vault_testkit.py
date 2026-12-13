"""Shared helpers: a fake GitHub, a fake clock and login shortcuts."""

import stat
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx2
from fastapi.testclient import TestClient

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


def make_settings(tmp_path: Path, **overrides: Any) -> VaultSettings:
    values: dict[str, Any] = {
        "data_dir": tmp_path / "data",
        "keys_dir": tmp_path / "keys",
        "certs_dir": tmp_path / "certs",
        "github_client_id": "gh-client",
    }
    values.update(overrides)
    return VaultSettings(**values)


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
