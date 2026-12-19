"""Apple Container's `host.container.internal` rule, restored by a root daemon."""

import plistlib
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from appkit_vault.agent import container_dns, launchd
from appkit_vault.agent.container_dns import ContainerDns, DnsRuleState

CONTAINER = "/opt/homebrew/bin/container"
IP = "203.0.113.113"
NOT_LOADED = 113


class FakeSystem:
    """sudo, launchctl and the Apple Container CLI against files below tmp_path."""

    def __init__(self, tmp_path: Path, *, fail: str = "") -> None:
        self.calls: list[list[str]] = []
        self.resolver = (
            tmp_path / "resolver" / "containerization.host.container.internal"
        )
        self.anchor = tmp_path / "pf.anchors" / "com.apple.container"
        self.plist = tmp_path / "LaunchDaemons" / f"{container_dns.DAEMON_LABEL}.plist"
        self.installed: dict[str, object] | None = None
        self.loaded = False
        self.fail = fail

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        command = list(command)
        self.calls.append(command)
        args = command[1:] if command[0] == "sudo" else command
        if self.fail and self.fail in " ".join(args):
            return self._done(command, 1, "not permitted")
        if args[0] == CONTAINER:
            self._container(args[3], args[4:])
        elif args[0] == "install":
            self.plist.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(args[-2], args[-1])
            self.installed = plistlib.loads(Path(args[-1]).read_bytes())
        elif args[0] == "rm":
            Path(args[-1]).unlink(missing_ok=True)
        elif args[0] == "launchctl":
            return self._launchctl(command, args[1])
        return self._done(command, 0)

    def write_rule(self, ip: str = IP) -> None:
        self.resolver.parent.mkdir(parents=True, exist_ok=True)
        self.resolver.write_text(
            "domain host.container.internal\nsearch host.container.internal\n"
            f"nameserver 127.0.0.1\nport 1053\noptions localhost:{ip}\n"
        )
        self.anchor.parent.mkdir(parents=True, exist_ok=True)
        self.anchor.write_text(
            f"rdr inet from any to {ip} -> 127.0.0.1 # host.container.internal\n"
        )

    def sudo_verbs(self) -> list[list[str]]:
        return [call[1:3] for call in self.calls if call[0] == "sudo"]

    def _container(self, verb: str, rest: list[str]) -> None:
        if verb == "create":
            self.write_rule(rest[rest.index("--localhost") + 1])
        if verb == "delete":
            self.resolver.unlink(missing_ok=True)
            self.anchor.unlink(missing_ok=True)

    def _launchctl(
        self, command: list[str], verb: str
    ) -> subprocess.CompletedProcess[str]:
        if verb == "bootstrap":
            self.loaded = True
        if verb == "bootout":
            self.loaded = False
        if verb == "print":
            return self._done(command, 0 if self.loaded else NOT_LOADED)
        return self._done(command, 0)

    @staticmethod
    def _done(
        command: list[str], code: int, err: str = ""
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, code, "", err)


def make_dns(
    system: FakeSystem, container: str | None = CONTAINER, ip: str = IP
) -> ContainerDns:
    return ContainerDns(
        ip,
        run=system,
        sleep=lambda _: None,
        container=container,
        resolver_file=system.resolver,
        anchor_file=system.anchor,
        daemon_plist=system.plist,
    )


class TestDaemonPlist:
    def test_runs_only_root_owned_system_tools(self) -> None:
        plist = container_dns.build_daemon_plist()

        assert plist["Label"] == f"{launchd.LABEL}.container-dns"
        assert plist["RunAtLoad"] is True
        assert "KeepAlive" not in plist
        assert plist["ProgramArguments"] == [
            "/bin/sh",
            "-c",
            "/sbin/pfctl -a com.apple/container -f /etc/pf.anchors/com.apple.container"
            " && /sbin/pfctl -E",
        ]


class TestInstall:
    def test_creates_rule_and_daemon(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)

        where = make_dns(system).install()

        assert where == str(system.plist)
        assert [
            "sudo",
            CONTAINER,
            "system",
            "dns",
            "create",
            "host.container.internal",
            "--localhost",
            "203.0.113.113",
        ] in system.calls
        install = next(call for call in system.calls if call[1] == "install")
        assert install[2:8] == ["-o", "root", "-g", "wheel", "-m", "644"]
        assert install[-1] == str(system.plist)
        assert system.installed == container_dns.build_daemon_plist()
        assert system.calls[-1] == [
            "sudo",
            "launchctl",
            "bootstrap",
            "system",
            str(system.plist),
        ]
        assert make_dns(system).state() == DnsRuleState(True, True, True)

    def test_keeps_an_existing_rule(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        system.write_rule()

        make_dns(system).install()

        assert [CONTAINER, "system"] not in system.sudo_verbs()

    def test_replaces_a_rule_with_another_address(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        system.write_rule("203.0.113.7")

        make_dns(system).install()

        verbs = [c[4] for c in system.calls if len(c) > 4 and c[1] == CONTAINER]
        assert verbs == ["delete", "create"]
        assert "localhost:203.0.113.113" in system.resolver.read_text()

    def test_uses_the_configured_address(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)

        make_dns(system, ip="198.51.100.9").install()

        assert "localhost:198.51.100.9" in system.resolver.read_text()
        assert make_dns(system, ip="198.51.100.9").state().active
        assert not make_dns(system).state().active

    def test_reloads_an_installed_daemon(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        dns = make_dns(system)
        dns.install()

        dns.install()

        bootout = [
            "sudo",
            "launchctl",
            "bootout",
            f"system/{container_dns.DAEMON_LABEL}",
        ]
        assert bootout in system.calls
        assert system.loaded

    def test_needs_the_container_cli_for_a_new_rule(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(container_dns.shutil, "which", lambda _: None)

        with pytest.raises(RuntimeError, match="Apple Container CLI"):
            make_dns(FakeSystem(tmp_path), container=None).install()

    def test_reports_sudo_errors(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path, fail="bootstrap")

        with pytest.raises(RuntimeError, match="not permitted"):
            make_dns(system).install()


class TestUninstall:
    def test_removes_daemon_and_rule(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        dns = make_dns(system)
        dns.install()

        assert dns.uninstall() is True

        assert not system.plist.exists()
        assert not system.resolver.exists()
        assert not system.loaded
        assert dns.state() == DnsRuleState(False, False, False)

    def test_nothing_installed(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)

        assert make_dns(system).uninstall() is False
        assert system.sudo_verbs() == []

    def test_is_installed(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        dns = make_dns(system)
        assert dns.is_installed() is False

        dns.install()

        assert dns.is_installed() is True


class TestState:
    def test_missing_files(self, tmp_path: Path) -> None:
        state = make_dns(FakeSystem(tmp_path)).state()

        assert state == DnsRuleState(resolver=False, redirect=False, daemon=False)
        assert not state.active

    def test_rule_without_daemon(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        system.write_rule()

        state = make_dns(system).state()

        assert state == DnsRuleState(resolver=True, redirect=True, daemon=False)
        assert not state.active
        assert "no boot daemon" in state.describe()

    def test_active(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        make_dns(system).install()

        state = make_dns(system).state()

        assert state.active
        assert state.describe() == "active"

    def test_unreadable_files_count_as_missing(self, tmp_path: Path) -> None:
        system = FakeSystem(tmp_path)
        system.resolver.mkdir(parents=True)

        assert make_dns(system).state().resolver is False
