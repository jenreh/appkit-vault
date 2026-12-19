"""`appkit-vault agent install | uninstall | status`: the vault in the background."""

import sys
from collections.abc import Callable
from typing import Annotated, NoReturn

import typer

from appkit_vault.agent.container_dns import ContainerDns
from appkit_vault.agent.launchd import LaunchdAgent
from appkit_vault.agent.process import BackgroundProcess
from appkit_vault.agent.service import Service
from appkit_vault.agent.windows import ScheduledTask
from appkit_vault.config import VaultSettings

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


# ValueError: invalid VAULT_* settings (pydantic ValidationError).
AGENT_ERRORS = (RuntimeError, OSError, ValueError)


def container_dns_for(platform: str | None = None) -> ContainerDns | None:
    """The Apple Container DNS rule; only macOS has one."""
    if (platform or sys.platform) != "darwin":
        return None
    return ContainerDns(str(VaultSettings().container_dns_ip))


ContainerDnsFlag = Annotated[
    bool,
    typer.Option(
        "--container-dns",
        help="macOS: also keep host.container.internal working for Apple Container "
        "after every reboot (root LaunchDaemon, asks for sudo once).",
    ),
]


@app.command()
def install(container_dns: ContainerDnsFlag = False) -> None:
    """Start the vault now and keep it running."""
    try:
        dns = container_dns_for() if container_dns else None
        if container_dns and dns is None:
            _fail("--container-dns is only for Apple Container on macOS.")
        service = service_for()
        where = service.install(sys.executable)
        typer.echo(f"Installed {where}; logs in {service.log_file}")
        if dns is not None:
            daemon = dns.install()
            typer.echo(f"Installed {daemon}; containers use host.container.internal")
    except AGENT_ERRORS as exc:
        _fail(str(exc))


@app.command()
def uninstall() -> None:
    """Stop the vault and remove the background service."""
    try:
        removed = service_for().uninstall()
        typer.echo("Agent removed." if removed else "No agent was installed.")
        dns = container_dns_for()
        if dns is not None and dns.is_installed():
            dns.uninstall()
            typer.echo("Container DNS rule removed.")
    except AGENT_ERRORS as exc:
        _fail(str(exc))


@app.command()
def status() -> None:
    """Exit 0 while the vault runs in the background."""
    try:
        running = service_for().is_running()
        typer.echo("running" if running else "not running")
        dns = container_dns_for()
        if dns is not None:
            typer.echo(f"container dns: {dns.state().describe()}")
    except AGENT_ERRORS as exc:
        _fail(str(exc))
    if not running:
        raise typer.Exit(1)
