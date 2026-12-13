"""Linux: a detached `serve`, because devcontainers have no service manager.

It runs until it is stopped or the container stops. In a devcontainer, run
`appkit-vault agent install` from `postStartCommand` to start it with the container.
"""

import os
import signal
import time
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Protocol

from appkit_vault.agent.service import LOG_NAME, Sleeper, serve_command
from appkit_vault.config import LOG_DIR, PID_FILE
from appkit_vault.files import ensure_dir, write_atomic

POLL = 0.2
STARTUP_POLLS = 10  # a vault that cannot start stops within two seconds
STOP_POLLS = 50
PID_FILE_MODE = 0o600
VAULT_MODULE = b"appkit_vault"


class Processes(Protocol):
    def start(self, command: Sequence[str], log: Path) -> int: ...

    def is_vault(self, pid: int) -> bool: ...

    def stop(self, pid: int) -> None: ...


class LinuxProcesses:
    """Processes as /proc shows them; the vault runs as `python -m appkit_vault`."""

    def __init__(self, proc_dir: Path = Path("/proc")) -> None:
        self._proc = proc_dir

    def start(self, command: Sequence[str], log: Path) -> int:
        """A child in its own session, so it outlives the shell that started it."""
        with log.open("ab") as output, Path(os.devnull).open("rb") as nothing:
            return os.posix_spawn(
                command[0],
                list(command),
                os.environ,
                file_actions=[
                    (os.POSIX_SPAWN_DUP2, nothing.fileno(), 0),
                    (os.POSIX_SPAWN_DUP2, output.fileno(), 1),
                    (os.POSIX_SPAWN_DUP2, output.fileno(), 2),
                ],
                setsid=True,
            )

    def is_vault(self, pid: int) -> bool:
        """False for another program that got the pid after a restart."""
        try:
            cmdline = (self._proc / str(pid) / "cmdline").read_bytes()
        except OSError:
            return False
        return VAULT_MODULE in cmdline.split(b"\0")

    def stop(self, pid: int) -> None:
        with suppress(ProcessLookupError):
            os.killpg(pid, signal.SIGTERM)


class BackgroundProcess:
    def __init__(
        self,
        *,
        pid_file: Path = PID_FILE,
        log_dir: Path = LOG_DIR,
        processes: Processes | None = None,
        sleep: Sleeper = time.sleep,
    ) -> None:
        self._pid_file = pid_file
        self._logs = log_dir
        self._processes = processes or LinuxProcesses()
        self._sleep = sleep

    @property
    def log_file(self) -> Path:
        return self._logs / LOG_NAME

    def install(self, python: str) -> str:
        self._stop()
        ensure_dir(self._logs)
        pid = self._processes.start(serve_command(python), self.log_file)
        write_atomic(self._pid_file, str(pid).encode(), mode=PID_FILE_MODE)
        if self._ended(pid, STARTUP_POLLS):
            self._pid_file.unlink(missing_ok=True)
            raise RuntimeError(f"The vault stopped at once; see {self.log_file}")
        return f"background process {pid}"

    def uninstall(self) -> bool:
        return self._stop()

    def is_running(self) -> bool:
        pid = self._pid()
        return pid is not None and self._processes.is_vault(pid)

    def _stop(self) -> bool:
        pid = self._pid()
        if pid is None:
            return False
        if self._processes.is_vault(pid):
            self._processes.stop(pid)
            if not self._ended(pid, STOP_POLLS):
                raise RuntimeError(f"The vault (process {pid}) did not stop.")
        self._pid_file.unlink(missing_ok=True)
        return True

    def _pid(self) -> int | None:
        try:
            return int(self._pid_file.read_text())
        except OSError, ValueError:
            return None

    def _ended(self, pid: int, polls: int) -> bool:
        for _ in range(polls):
            if not self._processes.is_vault(pid):
                return True
            self._sleep(POLL)
        return not self._processes.is_vault(pid)
