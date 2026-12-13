"""`appkit-vault agent install | uninstall | status`: a macOS launchd agent."""

import os
import plistlib
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

import typer

from appkit_vault.config import LOG_DIR
from appkit_vault.files import ensure_dir

LABEL = "de.rehpoehler.appkit-vault"
UNLOAD_POLL = 0.2
UNLOAD_POLLS = 50  # wait at most 10 seconds

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
Sleeper = Callable[[float], None]

app = typer.Typer(
    help="Run the vault in the background as a launchd agent (macOS).",
    no_args_is_help=True,
)


def _run(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        list(command), capture_output=True, text=True, check=False
    )


def plist_path(home: Path | None = None) -> Path:
    base = home if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def build_plist(python: str, log_dir: Path) -> dict[str, object]:
    return {
        "Label": LABEL,
        "ProgramArguments": [python, "-m", "appkit_vault", "serve"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "StandardOutPath": str(log_dir / "vault.log"),
        "StandardErrorPath": str(log_dir / "vault.log"),
    }


class Agent:
    """Writes the plist and talks to launchctl; macOS only."""

    def __init__(
        self,
        *,
        home: Path | None = None,
        log_dir: Path = LOG_DIR,
        run: Runner = _run,
        sleep: Sleeper = time.sleep,
        platform: str = sys.platform,
        uid: int | None = None,
    ) -> None:
        self._plist = plist_path(home)
        self._logs = log_dir
        self._run = run
        self._sleep = sleep
        self._platform = platform
        self._domain = f"gui/{os.getuid() if uid is None else uid}"
        self._service = f"{self._domain}/{LABEL}"

    def _require_macos(self) -> None:
        if self._platform != "darwin":
            raise RuntimeError("The launchd agent is available on macOS only.")

    def install(self, python: str) -> Path:
        self._require_macos()
        ensure_dir(self._logs)
        self._plist.parent.mkdir(parents=True, exist_ok=True)
        self._plist.write_bytes(plistlib.dumps(build_plist(python, self._logs)))
        # A loaded older version would keep running otherwise.
        self._unload()
        result = self._run(["launchctl", "bootstrap", self._domain, str(self._plist)])
        if result.returncode != 0:
            raise RuntimeError(f"launchctl bootstrap failed: {result.stderr.strip()}")
        return self._plist

    def uninstall(self) -> bool:
        self._require_macos()
        self._unload()
        if not self._plist.exists():
            return False
        self._plist.unlink()
        return True

    def is_loaded(self) -> bool:
        self._require_macos()
        return self._loaded()

    def _loaded(self) -> bool:
        return self._run(["launchctl", "print", self._service]).returncode == 0

    def _unload(self) -> None:
        """`bootout` returns before launchd has stopped the job, so wait for it."""
        self._run(["launchctl", "bootout", self._service])
        for _ in range(UNLOAD_POLLS):
            if not self._loaded():
                return
            self._sleep(UNLOAD_POLL)

    @property
    def log_file(self) -> Path:
        return self._logs / "vault.log"


def _agent() -> Agent:
    return Agent()


def _fail(message: str) -> None:
    typer.echo(f"Error: {message}", err=True)
    raise typer.Exit(1)


@app.command()
def install() -> None:
    """Start the vault at login and keep it running."""
    agent = _agent()
    try:
        path = agent.install(sys.executable)
    except (RuntimeError, OSError) as exc:
        _fail(str(exc))
        return
    typer.echo(f"Installed {path}; logs in {agent.log_file}")


@app.command()
def uninstall() -> None:
    """Stop the vault and remove the agent."""
    try:
        removed = _agent().uninstall()
    except RuntimeError as exc:
        _fail(str(exc))
        return
    typer.echo("Agent removed." if removed else "No agent was installed.")


@app.command()
def status() -> None:
    """Exit 0 when the agent is loaded."""
    try:
        loaded = _agent().is_loaded()
    except RuntimeError as exc:
        _fail(str(exc))
        return
    typer.echo("loaded" if loaded else "not loaded")
    if not loaded:
        raise typer.Exit(1)
