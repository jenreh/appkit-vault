"""macOS: a launchd agent that starts the vault at login and keeps it alive."""

import os
import plistlib
import time
from pathlib import Path

from appkit_vault.agent.service import (
    LOG_NAME,
    Runner,
    Sleeper,
    check,
    run_command,
    serve_command,
)
from appkit_vault.config import LOG_DIR
from appkit_vault.files import ensure_dir

LABEL = "de.rehpoehler.appkit-vault"
UNLOAD_POLL = 0.2
UNLOAD_POLLS = 50  # wait at most 10 seconds


def plist_path(home: Path | None = None) -> Path:
    base = home if home is not None else Path.home()
    return base / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def build_plist(python: str, log_file: Path) -> dict[str, object]:
    return {
        "Label": LABEL,
        "ProgramArguments": serve_command(python),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "StandardOutPath": str(log_file),
        "StandardErrorPath": str(log_file),
    }


class LaunchdAgent:
    def __init__(
        self,
        *,
        home: Path | None = None,
        log_dir: Path = LOG_DIR,
        run: Runner = run_command,
        sleep: Sleeper = time.sleep,
        uid: int | None = None,
    ) -> None:
        self._plist = plist_path(home)
        self._logs = log_dir
        self._run = run
        self._sleep = sleep
        self._domain = f"gui/{os.getuid() if uid is None else uid}"
        self._service = f"{self._domain}/{LABEL}"

    @property
    def log_file(self) -> Path:
        return self._logs / LOG_NAME

    def install(self, python: str) -> str:
        ensure_dir(self._logs)
        self._plist.parent.mkdir(parents=True, exist_ok=True)
        self._plist.write_bytes(plistlib.dumps(build_plist(python, self.log_file)))
        # A loaded older version would keep running otherwise.
        self._unload()
        check(self._run(["launchctl", "bootstrap", self._domain, str(self._plist)]))
        return str(self._plist)

    def uninstall(self) -> bool:
        self._unload()
        if not self._plist.exists():
            return False
        self._plist.unlink()
        return True

    def is_running(self) -> bool:
        return self._run(["launchctl", "print", self._service]).returncode == 0

    def _unload(self) -> None:
        """`bootout` returns before launchd has stopped the job, so wait for it."""
        self._run(["launchctl", "bootout", self._service])
        for _ in range(UNLOAD_POLLS):
            if not self.is_running():
                return
            self._sleep(UNLOAD_POLL)
