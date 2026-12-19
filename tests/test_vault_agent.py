"""`appkit-vault agent`: one command, a background service per platform."""

import os
import plistlib
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import agent, cli
from appkit_vault.agent import launchd
from appkit_vault.agent.container_dns import ContainerDns, DnsRuleState
from appkit_vault.agent.launchd import LaunchdAgent
from appkit_vault.agent.process import BackgroundProcess
from appkit_vault.agent.windows import ScheduledTask

NOT_LOADED = 113


class FakeLaunchctl:
    """launchctl whose `bootout` takes `unload_polls` status checks to finish."""

    def __init__(self, returncode: int = 0, *, unload_polls: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode
        self.unload_polls = unload_polls
        self._unloading: int | None = None

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        verb = command[1]
        if verb == "bootout":
            self._unloading = self.unload_polls
        if verb == "print" and self._unloading is not None:
            return self._unload_status(command)
        return subprocess.CompletedProcess(command, self.returncode, "", "denied")

    def _unload_status(
        self, command: Sequence[str]
    ) -> subprocess.CompletedProcess[str]:
        assert self._unloading is not None
        loaded = self._unloading > 0
        self._unloading -= 1
        return subprocess.CompletedProcess(command, 0 if loaded else NOT_LOADED, "", "")


class FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def make_launchd(
    tmp_path: Path, run: FakeLaunchctl, sleep: FakeSleep | None = None
) -> LaunchdAgent:
    return LaunchdAgent(
        home=tmp_path,
        log_dir=tmp_path / "logs",
        run=run,
        sleep=sleep or FakeSleep(),
        uid=501,
    )


class TestLaunchd:
    def test_install_writes_plist_and_bootstraps(self, tmp_path: Path) -> None:
        run = FakeLaunchctl()

        where = make_launchd(tmp_path, run).install("/opt/vault/bin/python")

        path = launchd.plist_path(tmp_path)
        plist = plistlib.loads(path.read_bytes())
        assert where == str(path)
        assert (
            path == tmp_path / "Library/LaunchAgents/de.rehpoehler.appkit-vault.plist"
        )
        assert plist["ProgramArguments"] == [
            "/opt/vault/bin/python",
            "-m",
            "appkit_vault",
            "serve",
        ]
        assert plist["KeepAlive"] is True
        assert (tmp_path / "logs").is_dir()
        assert run.calls[-1] == ["launchctl", "bootstrap", "gui/501", str(path)]

    def test_install_waits_until_the_old_agent_is_unloaded(
        self, tmp_path: Path
    ) -> None:
        run = FakeLaunchctl(unload_polls=3)
        sleep = FakeSleep()

        make_launchd(tmp_path, run, sleep).install("python")

        assert len(sleep.calls) == 3
        assert run.calls[-1][:2] == ["launchctl", "bootstrap"]

    def test_install_stops_waiting_after_the_timeout(self, tmp_path: Path) -> None:
        sleep = FakeSleep()

        make_launchd(tmp_path, FakeLaunchctl(unload_polls=10_000), sleep).install("py")

        assert len(sleep.calls) == launchd.UNLOAD_POLLS

    def test_install_reports_launchctl_errors(self, tmp_path: Path) -> None:
        with pytest.raises(RuntimeError, match="denied"):
            make_launchd(tmp_path, FakeLaunchctl(returncode=5)).install("python")

    def test_uninstall(self, tmp_path: Path) -> None:
        run = FakeLaunchctl()
        vault_agent = make_launchd(tmp_path, run)
        vault_agent.install("python")

        assert vault_agent.uninstall() is True
        assert vault_agent.uninstall() is False
        assert not launchd.plist_path(tmp_path).exists()
        assert [
            "launchctl",
            "bootout",
            "gui/501/de.rehpoehler.appkit-vault",
        ] in run.calls

    def test_status(self, tmp_path: Path) -> None:
        assert make_launchd(tmp_path, FakeLaunchctl()).is_running() is True
        assert make_launchd(tmp_path, FakeLaunchctl(NOT_LOADED)).is_running() is False


class TestChoice:
    @pytest.mark.parametrize(
        ("platform", "kind"),
        [
            ("darwin", LaunchdAgent),
            ("win32", ScheduledTask),
            ("linux", BackgroundProcess),
        ],
    )
    def test_one_service_per_platform(
        self, monkeypatch: pytest.MonkeyPatch, platform: str, kind: type
    ) -> None:
        # LaunchdAgent asks for the user id, which Windows does not have.
        monkeypatch.setattr(os, "getuid", lambda: 501, raising=False)

        assert isinstance(agent.service_for(platform), kind)

    def test_other_platforms_are_refused(self) -> None:
        with pytest.raises(RuntimeError, match="appkit-vault serve"):
            agent.service_for("freebsd")


class FakeService:
    def __init__(self, *, running: bool = True, error: str = "") -> None:
        self.running = running
        self.error = error
        self.log_file = Path("/logs/vault.log")

    def install(self, python: str) -> str:
        self._fail()
        return f"service for {python}"

    def uninstall(self) -> bool:
        self._fail()
        return False

    def is_running(self) -> bool:
        self._fail()
        return self.running

    def _fail(self) -> None:
        if self.error:
            raise RuntimeError(self.error)


@pytest.mark.parametrize(
    ("command", "service", "exit_code", "text"),
    [
        ("install", FakeService(), 0, "Installed service for"),
        ("install", FakeService(error="schtasks failed"), 1, "schtasks failed"),
        ("uninstall", FakeService(), 0, "No agent was installed"),
        ("status", FakeService(), 0, "running"),
        ("status", FakeService(running=False), 1, "not running"),
    ],
)
def test_cli(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    service: FakeService,
    exit_code: int,
    text: str,
) -> None:
    monkeypatch.setattr(agent, "service_for", lambda: service)
    monkeypatch.setattr(agent, "container_dns_for", lambda: None)

    result = CliRunner().invoke(cli.app, ["agent", command])

    assert result.exit_code == exit_code, result.output
    assert text in result.output
    assert "container dns" not in result.output


def test_cli_on_an_unsupported_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent.sys, "platform", "freebsd")

    for command in ("install", "uninstall", "status"):
        result = CliRunner().invoke(cli.app, ["agent", command])
        assert result.exit_code == 1
        assert "appkit-vault serve" in result.output


class FakeDns:
    def __init__(self, *, installed: bool = False, error: str = "") -> None:
        self.installed = installed
        self.error = error
        self.calls: list[str] = []

    def install(self) -> str:
        self.calls.append("install")
        if self.error:
            raise RuntimeError(self.error)
        self.installed = True
        return "/Library/LaunchDaemons/dns.plist"

    def uninstall(self) -> bool:
        self.calls.append("uninstall")
        self.installed = False
        return True

    def is_installed(self) -> bool:
        return self.installed

    def state(self) -> DnsRuleState:
        return DnsRuleState(self.installed, self.installed, self.installed)


class TestContainerDnsCli:
    @pytest.fixture
    def dns(self, monkeypatch: pytest.MonkeyPatch) -> FakeDns:
        fake = FakeDns()
        monkeypatch.setattr(agent, "service_for", FakeService)
        monkeypatch.setattr(agent, "container_dns_for", lambda: fake)
        return fake

    def test_install_with_container_dns(self, dns: FakeDns) -> None:
        result = CliRunner().invoke(cli.app, ["agent", "install", "--container-dns"])

        assert result.exit_code == 0, result.output
        assert dns.calls == ["install"]
        assert "host.container.internal" in result.output

    def test_install_without_flag_leaves_dns_alone(self, dns: FakeDns) -> None:
        result = CliRunner().invoke(cli.app, ["agent", "install"])

        assert result.exit_code == 0, result.output
        assert dns.calls == []

    def test_install_reports_dns_errors(self, dns: FakeDns) -> None:
        dns.error = "sudo failed: not permitted"

        result = CliRunner().invoke(cli.app, ["agent", "install", "--container-dns"])

        assert result.exit_code == 1
        assert "not permitted" in result.output

    def test_flag_needs_macos(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(agent, "container_dns_for", lambda: None)

        result = CliRunner().invoke(cli.app, ["agent", "install", "--container-dns"])

        assert result.exit_code == 1
        assert "only for Apple Container on macOS" in result.output

    def test_uninstall_removes_an_installed_rule(self, dns: FakeDns) -> None:
        dns.installed = True

        result = CliRunner().invoke(cli.app, ["agent", "uninstall"])

        assert result.exit_code == 0, result.output
        assert dns.calls == ["uninstall"]
        assert "Container DNS rule removed" in result.output

    def test_uninstall_keeps_a_rule_it_did_not_install(self, dns: FakeDns) -> None:
        result = CliRunner().invoke(cli.app, ["agent", "uninstall"])

        assert result.exit_code == 0, result.output
        assert dns.calls == []

    def test_status_shows_the_rule(self, dns: FakeDns) -> None:
        result = CliRunner().invoke(cli.app, ["agent", "status"])

        assert result.exit_code == 0, result.output
        assert "container dns: no resolver domain" in result.output


@pytest.mark.parametrize(("platform", "has_rule"), [("darwin", True), ("win32", False)])
def test_container_dns_only_on_macos(platform: str, has_rule: bool) -> None:
    assert isinstance(agent.container_dns_for(platform), ContainerDns) is has_rule


def test_container_dns_address_is_a_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAULT_CONTAINER_DNS_IP", "198.51.100.9")

    dns = agent.container_dns_for("darwin")

    assert dns is not None
    assert dns.redirect_ip == "198.51.100.9"


def test_container_dns_address_must_be_ipv4(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("VAULT_CONTAINER_DNS_IP", "::1")

    with pytest.raises(ValueError, match="IPv4"):
        agent.container_dns_for("darwin")


def test_cli_reports_a_bad_address(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(agent.sys, "platform", "darwin")
    monkeypatch.setattr(agent, "service_for", FakeService)
    monkeypatch.setenv("VAULT_CONTAINER_DNS_IP", "not-an-ip")

    result = CliRunner().invoke(cli.app, ["agent", "install", "--container-dns"])

    assert result.exit_code == 1
    assert "container_dns_ip" in result.output
