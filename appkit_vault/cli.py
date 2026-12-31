"""The `appkit-vault` command line."""

import ipaddress
import logging
import os
import ssl
import sys
from pathlib import Path
from typing import Annotated, NoReturn

import httpx2
import typer
import uvicorn
from sqlalchemy.exc import SQLAlchemyError

from appkit_vault import agent
from appkit_vault.agent import doctor as checkup
from appkit_vault.config import VaultSettings
from appkit_vault.crypto.keyring import KeyringError
from appkit_vault.crypto.passphrases import PassphraseError, read_passphrase
from appkit_vault.factory import (
    create_app,
    given_keyring,
    open_keyring,
    open_store,
)
from appkit_vault.files import ensure_dir
from appkit_vault.storage.database import Database, StoreError
from appkit_vault.storage.secrets import (
    SecretError,
    SecretProperties,
    SecretService,
    secret_names,
)
from appkit_vault.tls import ensure_tls
from appkit_vault.trust import trust_ca

app = typer.Typer(
    name="appkit-vault",
    help="Local, Azure Key Vault compatible secret store. Development use only.",
    no_args_is_help=True,
)
app.add_typer(agent.app, name="agent")

DataDir = Annotated[
    Path | None,
    typer.Option(
        "--data-dir",
        help="Keep data, keys and certs below this folder "
        "(default: VAULT_*_DIR or ~/.config/appkit-vault).",
    ),
]
Port = Annotated[int, typer.Option(help="HTTPS port.")]


STORE_ERRORS = (
    SecretError,
    StoreError,
    KeyringError,
    PassphraseError,
    ValueError,
    OSError,
)


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


def _locate(data_dir: Path | None) -> VaultSettings:
    """The settings for `data_dir`, without creating anything."""
    if data_dir is None:
        return VaultSettings()
    base = data_dir.expanduser()
    return VaultSettings(
        data_dir=base / "data", keys_dir=base / "keys", certs_dir=base / "certs"
    )


def _settings(data_dir: Path | None) -> VaultSettings:
    if data_dir is not None:
        ensure_dir(data_dir.expanduser())
    return _locate(data_dir)


CONTAINER_MARKERS = (Path("/.dockerenv"), Path("/run/.containerenv"))


def _in_container(platform: str = sys.platform) -> bool:
    """Containers run Linux, so on a Mac nothing can open a network bind."""
    if platform != "linux":
        return False
    marked = any(marker.exists() for marker in CONTAINER_MARKERS)
    return marked or os.environ.get("VAULT_IN_CONTAINER") == "1"


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _log_to(path: Path) -> None:
    """Send stdout and stderr to `path`; pythonw on Windows has neither."""
    ensure_dir(path.parent)
    # Open for the life of the process, line buffered so a crash loses nothing.
    stream = path.open("a", buffering=1, encoding="utf-8")  # noqa: SIM115
    sys.stdout = sys.stderr = stream


@app.command()
def serve(
    data_dir: DataDir = None,
    host: Annotated[
        str, typer.Option(help="Bind address; loopback only outside a container.")
    ] = "127.0.0.1",
    port: Port = 8443,
    log_level: Annotated[
        str, typer.Option(envvar="VAULT_LOG_LEVEL", help="Python log level.")
    ] = "INFO",
    log_file: Annotated[
        Path | None,
        typer.Option(help="Append all output here, for runs without a console."),
    ] = None,
) -> None:
    """Run the vault over HTTPS."""
    if not _is_loopback(host) and not _in_container():
        _fail(f"'{host}' is not a loopback address; the vault is for local use only.")
    if log_file is not None:
        _log_to(log_file)
    logging.basicConfig(
        level=log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        settings = _settings(data_dir)
        application = create_app(settings)
        tls = ensure_tls(settings.keys_dir, settings.certs_dir, settings.extra_hosts)
    except STORE_ERRORS as exc:
        _fail(str(exc))
    finally:
        for name in ("VAULT_INITIAL_PASSPHRASE", "VAULT_PASSPHRASE"):
            os.environ.pop(name, None)
    uvicorn.run(
        application,
        host=host,
        port=port,
        ssl_certfile=str(tls.certificate),
        ssl_keyfile=str(tls.key),
        # No reverse proxy support, and no query strings (OAuth codes) in logs.
        proxy_headers=False,
        access_log=False,
        server_header=False,
    )


@app.command()
def init(data_dir: DataDir = None) -> None:
    """Create the secret store, unless it exists. The server does it, too."""
    try:
        open_store(_settings(data_dir))
    except STORE_ERRORS as exc:
        _fail(str(exc))
    typer.echo("The secret store is ready.")


@app.command("rotate-key")
def rotate_key(
    data_dir: DataDir = None,
    new_passphrase_file: Annotated[
        Path | None,
        typer.Option(
            help="File with the new passphrase, for a store that is opened with "
            "VAULT_PASSPHRASE_FILE or VAULT_PASSPHRASE."
        ),
    ] = None,
) -> None:
    """Replace the passphrase; secret values are not re-encrypted."""
    try:
        settings = _settings(data_dir)
        if settings.has_given_passphrase != (new_passphrase_file is not None):
            _fail(
                "--new-passphrase-file belongs together with VAULT_PASSPHRASE_FILE "
                "or VAULT_PASSPHRASE."
            )
        database = Database(settings.database_source, create=False)
        if new_passphrase_file and (given := given_keyring(settings, database)):
            given.rotate(read_passphrase(new_passphrase_file, "--new-passphrase-file"))
            typer.echo("Now replace the passphrase in your deployment.")
        else:
            open_keyring(settings, database).rotate()
    except STORE_ERRORS as exc:
        _fail(str(exc))
    typer.echo("Passphrase rotated.")


def _health_error(ca: Path, port: int) -> str | None:
    """None when the vault answers over HTTPS, else the kind of failure."""
    try:
        response = httpx2.get(
            f"https://127.0.0.1:{port}/healthz",
            verify=ssl.create_default_context(cafile=str(ca)),
            trust_env=False,
            timeout=4,
        )
        response.raise_for_status()
    except (httpx2.HTTPError, OSError) as exc:
        return type(exc).__name__
    return None


@app.command()
def healthcheck(data_dir: DataDir = None, port: Port = 8443) -> None:
    """Exit 0 when the vault answers over HTTPS."""
    error = _health_error(_settings(data_dir).certs_dir / "ca.pem", port)
    if error is not None:
        _fail(f"unhealthy ({error})")


@app.command()
def doctor(data_dir: DataDir = None, port: Port = 8443) -> None:
    """Check the vault and how containers reach it; changes nothing."""
    ca = _locate(data_dir).certs_dir / "ca.pem"
    service_error = None
    try:
        running = agent.service_for().is_running()
    except (RuntimeError, OSError) as exc:
        running, service_error = False, str(exc)
    try:
        dns = agent.container_dns_for()
    except ValueError as exc:
        _fail(str(exc))
    checks = [
        *checkup.vault_checks(
            running=running,
            health_error=_health_error(ca, port),
            ca=ca,
            service_error=service_error,
        ),
        *checkup.container_checks(sys.platform, dns),
    ]
    for check in checks:
        typer.echo(checkup.render(check))
    if any(check.required and not check.ok for check in checks):
        raise typer.Exit(1)


@app.command()
def trust(data_dir: DataDir = None) -> None:
    """Make your browsers accept the vault's certificate."""
    try:
        note = trust_ca(_locate(data_dir).certs_dir / "ca.pem")
    except (RuntimeError, ValueError, OSError) as exc:
        _fail(str(exc))
    typer.echo(note)


NAME_HELP = "Secret name: letters, digits, '-'."


def _complete_secret_name(ctx: typer.Context, incomplete: str) -> list[str]:
    """Live secret names; completion stays quiet when there is no store."""
    try:
        settings = _locate(ctx.params.get("data_dir"))
        names = secret_names(Database(settings.database_source, create=False))
    except (*STORE_ERRORS, SQLAlchemyError):
        return []
    return [name for name in names if name.startswith(incomplete)]


Name = Annotated[str, typer.Argument(help=NAME_HELP)]
ExistingName = Annotated[
    str, typer.Argument(help=NAME_HELP, autocompletion=_complete_secret_name)
]
ContentType = Annotated[
    str | None, typer.Option("--content-type", help="Content type of the value.")
]


def _secrets(data_dir: Path | None) -> SecretService:
    """The secret store on disk; the server need not run."""
    settings = _settings(data_dir)
    Database(settings.database_source, create=False)
    return SecretService(*open_store(settings))


def _read_value() -> str:
    """A hidden prompt on a terminal, else stdin, so values stay out of history."""
    if sys.stdin.isatty():
        return typer.prompt("Value", hide_input=True)
    value = sys.stdin.read().removesuffix("\n").removesuffix("\r")
    if not value:
        _fail("The value is empty.")
    return value


@app.command("add")
def secret_add(
    name: Name, content_type: ContentType = None, data_dir: DataDir = None
) -> None:
    """Add a new secret. The value comes from stdin or a hidden prompt."""
    try:
        service = _secrets(data_dir)
        service.create(name, _read_value(), SecretProperties(content_type))
    except STORE_ERRORS as exc:
        _fail(str(exc))
    typer.echo(f"Added secret {name}.")


@app.command("update")
def secret_update(
    name: ExistingName, content_type: ContentType = None, data_dir: DataDir = None
) -> None:
    """Add a new version; content type and tags carry over unless given."""
    try:
        service = _secrets(data_dir)
        current = service.properties(name).properties
        properties = SecretProperties(
            content_type=content_type or current.content_type, tags=current.tags
        )
        service.set(name, _read_value(), properties)
    except STORE_ERRORS as exc:
        _fail(str(exc))
    typer.echo(f"Updated secret {name}.")


@app.command("delete")
def secret_delete(name: ExistingName, data_dir: DataDir = None) -> None:
    """Delete a secret; recover or purge it in the web interface."""
    try:
        _secrets(data_dir).delete(name)
    except STORE_ERRORS as exc:
        _fail(str(exc))
    typer.echo(f"Deleted secret {name}.")


@app.command("list")
def secret_list(data_dir: DataDir = None) -> None:
    """List the names of all secrets, never their values."""
    try:
        records = _secrets(data_dir).list_secrets()
    except STORE_ERRORS as exc:
        _fail(str(exc))
    for record in records:
        typer.echo(record.name)


def main() -> None:
    app()
