"""Builds the vault application."""

import secrets
import time
from collections.abc import Callable
from pathlib import Path

import httpx2
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from appkit_vault.api.errors import register_error_handlers
from appkit_vault.api.routes import router as api_router
from appkit_vault.auth.flows import LoginService
from appkit_vault.auth.identity import AccessPolicy, Allowlist
from appkit_vault.auth.providers import GitHubProvider
from appkit_vault.auth.routes import router as auth_router
from appkit_vault.auth.sessions import UiSessions
from appkit_vault.auth.tokens import TokenService
from appkit_vault.config import VaultSettings
from appkit_vault.context import Services
from appkit_vault.crypto.keyring import Keyring
from appkit_vault.files import ensure_dir, write_atomic
from appkit_vault.guard import LocalOnlyGuard
from appkit_vault.storage.database import Database
from appkit_vault.storage.secrets import SecretService
from appkit_vault.ui.pages import STATIC_DIR, register_ui_handlers
from appkit_vault.ui.routes import router as ui_router

SIGNING_KEY_FILE = "jwt.key"


def _signing_key(path: Path) -> bytes:
    if not path.is_file():
        write_atomic(path, secrets.token_bytes(32))
    return path.read_bytes()


def create_app(
    settings: VaultSettings,
    *,
    http_client: httpx2.Client | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    """Configuration errors are raised before anything touches the volumes."""
    http = http_client or httpx2.Client(timeout=15)
    if not settings.github_client_id:
        raise ValueError(
            "No GitHub OAuth app configured: set VAULT_GITHUB_CLIENT_ID "
            "(an OAuth app with Device Flow enabled)."
        )
    allowlist = Allowlist.parse(settings.allowed_principals)
    provider = GitHubProvider(settings.github_client_id, http)

    ensure_dir(settings.keys_dir)
    database = Database(settings.database_path)
    initial = settings.initial_passphrase
    cipher = Keyring(settings.keys_dir, database).open(
        initial.get_secret_value() if initial else None
    )
    secret_service = SecretService(database, cipher, clock)
    access = AccessPolicy(allowlist, database)

    app = FastAPI(title="appkit-vault", docs_url=None, redoc_url=None, openapi_url=None)
    app.router.redirect_slashes = False
    app.state.services = Services(
        secrets=secret_service,
        logins=LoginService(provider, access, clock),
        tokens=TokenService(
            database,
            _signing_key(settings.keys_dir / SIGNING_KEY_FILE),
            access,
            clock,
        ),
        sessions=UiSessions(database, access, clock),
    )
    app.add_middleware(LocalOnlyGuard, extra_hosts=settings.extra_hosts)
    register_error_handlers(app)
    register_ui_handlers(app)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(api_router)
    app.mount("/ui/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(ui_router)
    return app
