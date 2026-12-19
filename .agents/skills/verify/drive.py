"""Run a throwaway vault over real HTTPS and drive it with the Azure SDK.

Data, keys and certificates live in a temporary folder, GitHub is faked and
neither vault.env nor the keychain is touched.
"""

import argparse
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

# Settings of the real vault must not leak into the throwaway one.
for name in [name for name in os.environ if name.startswith("VAULT_")]:
    del os.environ[name]

import httpx2
import uvicorn
from azure.core.credentials import AccessToken
from azure.keyvault.secrets import SecretClient
from vault_testkit import DEVICE_GRANT, FakeClock, FakeIdp, make_settings

from appkit_vault.config import VaultSettings
from appkit_vault.factory import create_app
from appkit_vault.tls import ensure_tls

VaultSettings.model_config["env_file"] = None


class StaticCredential:
    def __init__(self, token: str) -> None:
        self.token = token

    def get_token(self, *scopes: str, **kwargs: object) -> AccessToken:
        return AccessToken(self.token, int(time.time()) + 3600)


def sign_in(url: str, ca: Path) -> str:
    with httpx2.Client(base_url=url, verify=str(ca), trust_env=False) as http:
        device = http.post("/auth/device").raise_for_status().json()
        form = {"grant_type": DEVICE_GRANT, "device_code": device["device_code"]}
        return http.post("/auth/token", data=form).raise_for_status().json()[
            "access_token"
        ]


def round_trip(url: str, ca: Path) -> None:
    with SecretClient(
        vault_url=url,
        credential=StaticCredential(sign_in(url, ca)),
        verify_challenge_resource=False,
        connection_verify=str(ca),
    ) as client:
        client.set_secret("verify-smoke", "value-1")
        assert client.get_secret("verify-smoke").value == "value-1"
        print("set and get: ok")
        client.begin_delete_secret("verify-smoke").result()
        client.purge_deleted_secret("verify-smoke")
        print("delete and purge: ok")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8444)
    parser.add_argument("--keep", action="store_true", help="keep serving")
    args = parser.parse_args()

    with tempfile.TemporaryDirectory() as folder:
        settings = make_settings(Path(folder), passphrase_store="file")
        app = create_app(settings, http_client=FakeIdp(FakeClock()).client)
        tls = ensure_tls(settings.keys_dir, settings.certs_dir, [])
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=args.port,
                ssl_certfile=str(tls.certificate),
                ssl_keyfile=str(tls.key),
                log_level="warning",
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        while not server.started:
            if not thread.is_alive():
                sys.exit(f"Server did not start; is port {args.port} in use?")
            time.sleep(0.05)
        url = f"https://localhost:{args.port}"
        try:
            round_trip(url, tls.ca)
            if args.keep:
                print(f"Serving {url}/ui with CA {tls.ca}; Ctrl+C stops.", flush=True)
                thread.join()
        finally:
            server.should_exit = True
            thread.join()


if __name__ == "__main__":
    main()
