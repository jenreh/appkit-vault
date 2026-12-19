"""The Linux agent: a detached `serve`, for devcontainers without systemd."""

import os
import signal
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import pytest

from appkit_vault.agent.process import BackgroundProcess, LinuxProcesses


class FakeProcesses:
    def __init__(self, *, dies_at_start: bool = False, ignores_stop: bool = False):
        self.dies_at_start = dies_at_start
        self.ignores_stop = ignores_stop
        self.running: set[int] = set()
        self.started: list[tuple[list[str], Path]] = []
        self.stopped: list[int] = []

    def start(self, command: Sequence[str], log: Path) -> int:
        pid = 4000 + len(self.started)
        self.started.append((list(command), log))
        if not self.dies_at_start:
            self.running.add(pid)
        return pid

    def is_vault(self, pid: int) -> bool:
        return pid in self.running

    def stop(self, pid: int) -> None:
        self.stopped.append(pid)
        if not self.ignores_stop:
            self.running.discard(pid)


def make_service(tmp_path: Path, processes: FakeProcesses) -> BackgroundProcess:
    return BackgroundProcess(
        pid_file=tmp_path / "vault.pid",
        log_dir=tmp_path / "logs",
        processes=processes,
        sleep=lambda _: None,
    )


class TestBackgroundProcess:
    def test_install_starts_a_detached_vault(self, tmp_path: Path) -> None:
        processes = FakeProcesses()
        service = make_service(tmp_path, processes)

        where = service.install("/opt/vault/bin/python")

        command, log = processes.started[0]
        assert command == ["/opt/vault/bin/python", "-m", "appkit_vault", "serve"]
        assert log == tmp_path / "logs" / "vault.log"
        assert where == "background process 4000"
        assert service.is_running()

    def test_reinstall_stops_the_old_vault(self, tmp_path: Path) -> None:
        processes = FakeProcesses()
        service = make_service(tmp_path, processes)
        service.install("python")

        service.install("python")

        assert processes.stopped == [4000]
        assert processes.running == {4001}

    def test_a_vault_that_stops_at_once_is_reported(self, tmp_path: Path) -> None:
        service = make_service(tmp_path, FakeProcesses(dies_at_start=True))

        with pytest.raises(RuntimeError, match=r"vault\.log"):
            service.install("python")

        assert not service.is_running()
        assert not (tmp_path / "vault.pid").exists()

    def test_a_reused_pid_is_left_alone(self, tmp_path: Path) -> None:
        # After a container restart the old pid may belong to another program.
        (tmp_path / "vault.pid").write_text("4711")
        processes = FakeProcesses()
        service = make_service(tmp_path, processes)

        assert not service.is_running()
        service.install("python")

        assert 4711 not in processes.stopped

    def test_uninstall(self, tmp_path: Path) -> None:
        processes = FakeProcesses()
        service = make_service(tmp_path, processes)
        service.install("python")

        assert service.uninstall() is True
        assert service.uninstall() is False
        assert processes.running == set()

    def test_a_vault_that_does_not_stop_is_reported(self, tmp_path: Path) -> None:
        service = make_service(tmp_path, FakeProcesses(ignores_stop=True))
        service.install("python")

        with pytest.raises(RuntimeError, match="did not stop"):
            service.uninstall()


class TestLinuxProcesses:
    def test_recognises_the_vault_by_its_command_line(self, tmp_path: Path) -> None:
        for pid, cmdline in {
            "10": b"/venv/bin/python\0-m\0appkit_vault\0serve\0",
            "11": b"/usr/bin/python\0-m\0pytest\0",
            "12": b"",  # a zombie has no command line
        }.items():
            (tmp_path / pid).mkdir()
            (tmp_path / pid / "cmdline").write_bytes(cmdline)
        processes = LinuxProcesses(proc_dir=tmp_path)

        assert processes.is_vault(10)
        assert not processes.is_vault(11)
        assert not processes.is_vault(12)
        assert not processes.is_vault(13)

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX sessions")
    def test_start_writes_the_log_and_stop_ends_the_session(
        self, tmp_path: Path
    ) -> None:
        log = tmp_path / "vault.log"
        processes = LinuxProcesses()
        script = "import sys, time; print('ready', flush=True); time.sleep(30)"

        pid = processes.start([sys.executable, "-c", script], log)
        for _ in range(50):
            if log.read_text():
                break
            time.sleep(0.1)
        session = os.getsid(pid)
        processes.stop(pid)
        _, status = os.waitpid(pid, 0)

        assert log.read_text() == "ready\n"
        assert session == pid
        assert os.WIFSIGNALED(status)
        assert os.WTERMSIG(status) == signal.SIGTERM

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX sessions")
    def test_stop_of_a_gone_process_is_quiet(self) -> None:
        LinuxProcesses().stop(2**22 + 1)
