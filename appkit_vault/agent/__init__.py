"""`appkit-vault agent install | uninstall | status`: the vault in the background."""

import sys
from collections.abc import Callable
from typing import NoReturn

import typer

from appkit_vault.agent.launchd import LaunchdAgent
from appkit_vault.agent.process import BackgroundProcess
from appkit_vault.agent.service import Service
from appkit_vault.agent.windows import ScheduledTask

SERVICES: dict[str, Callable[[], Service]] = {
    "darwin": LaunchdAgent,
    "win32": ScheduledTask,
    "linux": BackgroundProcess,
}

app = typer.Typer(
    help="Run the vault in the background: a launchd agent on macOS, a scheduled "
    "task on Windows, a detached process on Linux and in devcontainers.",
    no_args_is_help=True,
)


def service_for(platform: str | None = None) -> Service:
    platform = platform or sys.platform
    if platform not in SERVICES:
        raise RuntimeError(
            f"No background service on {platform}; run `appkit-vault serve` instead."
        )
    return SERVICES[platform]()


def _fail(message: str) -> NoReturn:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


@app.command()
def install() -> None:
    """Start the vault now and keep it running."""
    try:
        service = service_for()
        where = service.install(sys.executable)
    except (RuntimeError, OSError) as exc:
        _fail(str(exc))
    typer.echo(f"Installed {where}; logs in {service.log_file}")


@app.command()
def uninstall() -> None:
    """Stop the vault and remove the background service."""
    try:
        removed = service_for().uninstall()
    except (RuntimeError, OSError) as exc:
        _fail(str(exc))
    typer.echo("Agent removed." if removed else "No agent was installed.")


@app.command()
def status() -> None:
    """Exit 0 while the vault runs in the background."""
    try:
        running = service_for().is_running()
    except (RuntimeError, OSError) as exc:
        _fail(str(exc))
    typer.echo("running" if running else "not running")
    if not running:
        raise typer.Exit(1)
