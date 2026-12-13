"""Windows: a Task Scheduler task that starts the vault at logon."""

import getpass
import os
import subprocess
import tempfile
import xml.etree.ElementTree as ET  # noqa: S405  # builds XML, parses none
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from pathlib import Path

from appkit_vault.agent.service import (
    LOG_NAME,
    Runner,
    check,
    run_command,
    serve_command,
)
from appkit_vault.config import LOG_DIR
from appkit_vault.files import ensure_dir

TASK_NAME = "appkit-vault"
TASK_NS = "http://schemas.microsoft.com/windows/2004/02/mit/task"

# A task stops after 72 hours and on battery unless told otherwise.
SETTINGS = {
    "MultipleInstancesPolicy": "IgnoreNew",
    "DisallowStartIfOnBatteries": "false",
    "StopIfGoingOnBatteries": "false",
    "ExecutionTimeLimit": "PT0S",
}
RESTART = {"Interval": "PT1M", "Count": "999"}


def _current_user() -> str:
    domain = os.environ.get("USERDOMAIN") or os.environ.get("COMPUTERNAME", "")
    name = getpass.getuser()
    return f"{domain}\\{name}" if domain else name


def _windowless(python: str) -> str:
    """pythonw.exe, so that no console window opens at logon."""
    path = Path(python)
    quiet = path.with_name("pythonw.exe")
    return (
        str(quiet) if path.name.lower() == "python.exe" and quiet.exists() else python
    )


def _add(parent: ET.Element, tag: str, text: str | None = None) -> ET.Element:
    element = ET.SubElement(parent, f"{{{TASK_NS}}}{tag}")
    element.text = text
    return element


def _add_all(parent: ET.Element, values: dict[str, str]) -> None:
    for tag, text in values.items():
        _add(parent, tag, text)


def build_task(command: Sequence[str], user: str) -> str:
    """The task definition: at logon of `user`, without elevation."""
    ET.register_namespace("", TASK_NS)
    task = ET.Element(f"{{{TASK_NS}}}Task", version="1.2")
    _add(_add(task, "RegistrationInfo"), "Description", "appkit-vault secret store")
    _add_all(_add(_add(task, "Triggers"), "LogonTrigger"), {"UserId": user})
    principal = _add(_add(task, "Principals"), "Principal")
    principal.set("id", "Author")
    _add_all(
        principal,
        {
            "UserId": user,
            "LogonType": "InteractiveToken",
            "RunLevel": "LeastPrivilege",
        },
    )
    settings = _add(task, "Settings")
    _add_all(settings, SETTINGS)
    _add_all(_add(settings, "RestartOnFailure"), RESTART)
    actions = _add(task, "Actions")
    actions.set("Context", "Author")
    _add_all(
        _add(actions, "Exec"),
        {
            "Command": command[0],
            "Arguments": subprocess.list2cmdline(command[1:]),
        },
    )
    body = ET.tostring(task, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-16"?>\n{body}'


@contextmanager
def _task_file(xml: str) -> Generator[Path]:
    """schtasks reads the definition from a file, in UTF-16 like its exports."""
    descriptor, name = tempfile.mkstemp(suffix=".xml")
    os.close(descriptor)
    path = Path(name)
    try:
        path.write_text(xml, encoding="utf-16")
        yield path
    finally:
        path.unlink(missing_ok=True)


class ScheduledTask:
    """Restarts the vault after a failure; needs no administrator rights."""

    def __init__(
        self,
        *,
        log_dir: Path = LOG_DIR,
        run: Runner = run_command,
        user: str | None = None,
    ) -> None:
        self._logs = log_dir
        self._run = run
        self._user = user or _current_user()

    @property
    def log_file(self) -> Path:
        return self._logs / LOG_NAME

    def install(self, python: str) -> str:
        ensure_dir(self._logs)
        command = serve_command(_windowless(python), self.log_file)
        self._end()  # a running older version would keep the port
        with _task_file(build_task(command, self._user)) as path:
            check(self._schtasks("/Create", "/XML", str(path), "/F"))
        check(self._schtasks("/Run"))
        return f"scheduled task {TASK_NAME}"

    def uninstall(self) -> bool:
        if self._schtasks("/Query").returncode != 0:
            return False
        self._end()
        check(self._schtasks("/Delete", "/F"))
        return True

    def is_running(self) -> bool:
        # schtasks prints a translated status; PowerShell's State is not translated.
        state = f"(Get-ScheduledTask -TaskName '{TASK_NAME}' -ErrorAction Stop).State"
        result = self._run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", state]
        )
        return result.returncode == 0 and result.stdout.strip() == "Running"

    def _end(self) -> None:
        """Stop a running instance; fails quietly when there is none."""
        self._schtasks("/End")

    def _schtasks(self, verb: str, *arguments: str) -> subprocess.CompletedProcess[str]:
        return self._run(["schtasks", verb, "/TN", TASK_NAME, *arguments])
