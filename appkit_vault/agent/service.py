"""What a background service of the vault offers, and how it starts the vault."""

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

LOG_NAME = "vault.log"

Runner = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]
Sleeper = Callable[[float], None]


class Service(Protocol):
    @property
    def log_file(self) -> Path: ...

    def install(self, python: str) -> str:
        """Start the vault now and keep it running; returns what was installed."""
        ...

    def uninstall(self) -> bool:
        """Stop the vault; False when nothing was installed."""
        ...

    def is_running(self) -> bool: ...


def run_command(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        list(command), capture_output=True, text=True, check=False
    )


def check(result: subprocess.CompletedProcess[str]) -> None:
    if result.returncode != 0:
        name = " ".join(result.args[:2])
        reason = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"{name} failed: {reason}")


def serve_command(python: str, log_file: Path | None = None) -> list[str]:
    command = [python, "-m", "appkit_vault", "serve"]
    if log_file is None:
        return command
    return [*command, "--log-file", str(log_file)]
