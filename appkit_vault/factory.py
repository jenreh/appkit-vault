"""Builds the vault application."""

import secrets
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx2
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles

from appkit_vault.api.errors import HANDLED_ERRORS, translate
from appkit_vault.api.routes import router as api_router
from appkit_vault.auth.flows import LoginService
from appkit_vault.auth.identity import AccessPolicy, Allowlist
from appkit_vault.auth.passkeys import Passkeys
from appkit_vault.auth.providers import GitHubProvider
from appkit_vault.auth.routes import router as auth_router
from appkit_vault.auth.sessions import UiSessions
from appkit_vault.auth.tokens import TokenService
from appkit_vault.config import VaultSettings
from appkit_vault.context import Services
from appkit_vault.crypto.envelope import DataCipher
from appkit_vault.crypto.keyring import GivenKeyring, Keyring, KeyringError
from appkit_vault.crypto.passphrases import (
    FilePassphrases,
    PassphraseError,
    keychain_passphrases,
    read_passphrase,
)
from appkit_vault.files import ensure_dir, write_atomic
from appkit_vault.guard import LocalOnlyGuard
from appkit_vault.storage.database import Database
from appkit_vault.storage.secrets import SecretService
from appkit_vault.ui.pages import STATIC_DIR, error_page, register_ui_handlers
from appkit_vault.ui.passkeys import router as passkey_router
from appkit_vault.ui.routes import router as ui_router

SIGNING_KEY_FILE = "jwt.key"


def _signing_key(path: Path) -> bytes:
    if not path.is_file():
        write_atomic(path, secrets.token_bytes(32))
    return path.read_bytes()


def _register_error_handler(app: FastAPI) -> None:
    """One mapping of errors; pages below the UI prefix get it as HTML."""

    async def handle(request: Request, exc: Exception) -> Response:
        error = translate(exc)
        if request.url.path.startswith(ui_router.prefix):
            return error_page(request, error.status, error.message)
        return error.response()

    for kind in HANDLED_ERRORS:
        app.add_exception_handler(kind, handle)


def open_keyring(settings: VaultSettings, database: Database) -> Keyring:
    """The keyring of `settings.passphrase_store`; key files move to the keychain."""
    files = FilePassphrases(settings.keys_dir)
    if settings.passphrase_store == "file":  # noqa: S105  # a store name
        return Keyring(settings.keys_dir, database, files)
    vault_id = database.claim_meta("vault_id", uuid.uuid4().hex)
    keychain = keychain_passphrases(vault_id)
    return Keyring(settings.keys_dir, database, keychain, legacy=(files,))


def given_keyring(settings: VaultSettings, database: Database) -> GivenKeyring | None:
    """The keyring of a passphrase from the operator, None without one."""
    if settings.passphrase_file:
        try:
            passphrase = read_passphrase(
                settings.passphrase_file, "VAULT_PASSPHRASE_FILE"
            )
        except PassphraseError as exc:
            raise KeyringError(str(exc)) from exc
    elif settings.passphrase:
        passphrase = settings.passphrase.get_secret_value()
    else:
        return None
    return GivenKeyring(settings.keys_dir, database, passphrase)


def open_store(settings: VaultSettings) -> tuple[Database, DataCipher]:
    """The database and its unlocked data key; a new store is created."""
    ensure_dir(settings.keys_dir)
    database = Database(settings.database_source)
    if given := given_keyring(settings, database):
        return database, given.open()
    initial = settings.initial_passphrase
    cipher = open_keyring(settings, database).open(
        initial.get_secret_value() if initial else None
    )
    return database, cipher


@dataclass(frozen=True)
class SecretReader:
    """Reads secrets for an application in the same process."""

    _service: SecretService

    def get(self, name: str) -> str:
        """The latest value. Raises `SecretError` if there is none to read."""
        return self._service.get(name).value or ""

    def names(self) -> list[str]:
        return [record.name for record in self._service.list_secrets()]


def open_reader(settings: VaultSettings | None = None) -> SecretReader:
    """Open an existing store with the operator's passphrase; changes nothing.

    Raises:
        StoreError: If the database cannot be reached or holds no vault.
        KeyringError: If the passphrase is missing or wrong.
    """
    settings = settings or VaultSettings()
    database = Database(settings.database_source, create=False)
    given = given_keyring(settings, database)
    if given is None:
        raise KeyringError("Set VAULT_PASSPHRASE_FILE or VAULT_PASSPHRASE.")
    return SecretReader(SecretService(database, given.unlock()))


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

    database, cipher = open_store(settings)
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
        passkeys=Passkeys(database, access, clock),
    )
    app.add_middleware(LocalOnlyGuard, extra_hosts=settings.extra_hosts)
    _register_error_handler(app)
    register_ui_handlers(app)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth_router)
    app.include_router(api_router)
    app.mount("/ui/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(passkey_router)
    app.include_router(ui_router)
    return app
