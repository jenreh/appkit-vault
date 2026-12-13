"""The Windows agent: a Task Scheduler task that starts the vault at logon."""

import subprocess
import xml.etree.ElementTree as ET  # noqa: S405  # parses XML this test wrote
from collections.abc import Sequence
from pathlib import Path

import pytest

from appkit_vault.agent.windows import TASK_NAME, ScheduledTask

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
USER = r"WORKSTATION\jens"


class FakeWindows:
    """schtasks and PowerShell, with one task that may exist."""

    def __init__(self, *, state: str = "", fail: str = "") -> None:
        self.calls: list[list[str]] = []
        self.state = state
        self.fail = fail
        self.task: ET.Element | None = None
        self.task_file: Path | None = None

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        if command[0] == "powershell":
            return self._done(command, 0 if self.state else 1, self.state + "\r\n")
        verb = command[1]
        if verb == self.fail:
            return self._done(command, 1, "", "Access is denied.")
        if verb == "/Create":
            self.task_file = Path(command[command.index("/XML") + 1])
            xml = self.task_file.read_text(encoding="utf-16")
            self.task = ET.fromstring(xml)  # noqa: S314
            self.state = "Ready"
        if verb == "/Run":
            self.state = "Running"
        if verb == "/Delete":
            self.state = ""
        if verb in {"/Query", "/End"} and not self.state:
            return self._done(command, 1, "", "The system cannot find the file.")
        return self._done(command, 0, "")

    def verbs(self) -> list[str]:
        return [call[1] for call in self.calls if call[0] == "schtasks"]

    @staticmethod
    def _done(
        command: Sequence[str], code: int, out: str, err: str = ""
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, code, out, err)


def make_task(tmp_path: Path, run: FakeWindows) -> ScheduledTask:
    return ScheduledTask(log_dir=tmp_path / "logs", run=run, user=USER)


def text(task: ET.Element | None, path: str) -> str | None:
    assert task is not None
    return task.findtext(path, namespaces=NS)


class TestInstall:
    def test_starts_at_logon_of_this_user_only(self, tmp_path: Path) -> None:
        run = FakeWindows()

        make_task(tmp_path, run).install(r"C:\vault\Scripts\python.exe")

        assert text(run.task, "t:Triggers/t:LogonTrigger/t:UserId") == USER
        assert text(run.task, "t:Principals/t:Principal/t:UserId") == USER
        assert text(run.task, "t:Principals/t:Principal/t:RunLevel") == (
            "LeastPrivilege"
        )

    def test_runs_without_time_limit_and_restarts(self, tmp_path: Path) -> None:
        run = FakeWindows()

        make_task(tmp_path, run).install("python.exe")

        assert text(run.task, "t:Settings/t:ExecutionTimeLimit") == "PT0S"
        assert text(run.task, "t:Settings/t:RestartOnFailure/t:Interval") == "PT1M"
        assert text(run.task, "t:Settings/t:StopIfGoingOnBatteries") == "false"

    def test_serves_into_the_log_file(self, tmp_path: Path) -> None:
        run = FakeWindows()
        logs = tmp_path / "my logs"

        ScheduledTask(log_dir=logs, run=run, user=USER).install("python.exe")

        arguments = text(run.task, "t:Actions/t:Exec/t:Arguments")
        assert arguments == f'-m appkit_vault serve --log-file "{logs / "vault.log"}"'
        assert logs.is_dir()

    def test_uses_the_windowless_python_next_to_python(self, tmp_path: Path) -> None:
        python = tmp_path / "Scripts" / "python.exe"
        python.parent.mkdir()
        python.touch()
        (tmp_path / "Scripts" / "pythonw.exe").touch()
        run = FakeWindows()

        make_task(tmp_path, run).install(str(python))

        assert text(run.task, "t:Actions/t:Exec/t:Command") == str(
            tmp_path / "Scripts" / "pythonw.exe"
        )

    def test_replaces_a_running_task_and_starts_it(self, tmp_path: Path) -> None:
        run = FakeWindows(state="Running")

        where = make_task(tmp_path, run).install("python.exe")

        assert run.verbs() == ["/End", "/Create", "/Run"]
        assert ["/TN", TASK_NAME] == run.calls[1][2:4]
        assert where == f"scheduled task {TASK_NAME}"
        assert run.task_file is not None
        assert not run.task_file.exists()

    def test_reports_errors(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError, match="Access is denied"):
            make_task(tmp_path, FakeWindows(fail="/Create")).install("python.exe")


class TestLifecycle:
    def test_uninstall(self, tmp_path: Path) -> None:
        run = FakeWindows()
        task = make_task(tmp_path, run)
        task.install("python.exe")

        assert task.uninstall() is True
        assert task.uninstall() is False
        assert "/Delete" in run.verbs()

    @pytest.mark.parametrize(
        ("state", "running"), [("Running", True), ("Ready", False), ("", False)]
    )
    def test_status(self, tmp_path: Path, state: str, running: bool) -> None:
        # schtasks prints a translated status; PowerShell's State is not translated.
        assert make_task(tmp_path, FakeWindows(state=state)).is_running() is running
