"""The macOS launchd agent and identities stored by older versions."""

import plistlib
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import agent, cli
from appkit_vault.auth.identity import Identity


class FakeLaunchctl:
    def __init__(self, returncode: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        self.calls.append(list(command))
        return subprocess.CompletedProcess(command, self.returncode, "", "denied")


def make_agent(
    tmp_path: Path, run: FakeLaunchctl, platform: str = "darwin"
) -> agent.Agent:
    return agent.Agent(home=tmp_path, run=run, platform=platform, uid=501)


def test_install_writes_plist_and_bootstraps(tmp_path: Path) -> None:
    run = FakeLaunchctl()

    path = make_agent(tmp_path, run).install("/opt/vault/bin/python")

    plist = plistlib.loads(path.read_bytes())
    assert path == tmp_path / "Library/LaunchAgents/de.rehpoehler.appkit-vault.plist"
    assert plist["ProgramArguments"] == [
        "/opt/vault/bin/python",
        "-m",
        "appkit_vault",
        "serve",
    ]
    assert plist["KeepAlive"] is True
    assert (tmp_path / ".config/appkit/vault-server/logs").is_dir()
    assert run.calls[-1] == ["launchctl", "bootstrap", "gui/501", str(path)]


def test_install_reports_launchctl_errors(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="denied"):
        make_agent(tmp_path, FakeLaunchctl(returncode=5)).install("python")


def test_uninstall(tmp_path: Path) -> None:
    run = FakeLaunchctl()
    vault_agent = make_agent(tmp_path, run)
    vault_agent.install("python")

    assert vault_agent.uninstall() is True
    assert vault_agent.uninstall() is False
    assert not agent.plist_path(tmp_path).exists()
    assert run.calls[-1][:2] == ["launchctl", "bootout"]


def test_status(tmp_path: Path) -> None:
    assert make_agent(tmp_path, FakeLaunchctl()).is_loaded() is True
    assert make_agent(tmp_path, FakeLaunchctl(returncode=113)).is_loaded() is False


def test_macos_only(tmp_path: Path) -> None:
    linux = make_agent(tmp_path, FakeLaunchctl(), platform="linux")

    with pytest.raises(RuntimeError, match="macOS"):
        linux.install("python")


@pytest.mark.parametrize(
    ("command", "returncode", "exit_code", "text"),
    [
        ("install", 0, 0, "Installed"),
        ("install", 5, 1, "launchctl bootstrap failed"),
        ("uninstall", 0, 0, "No agent was installed"),
        ("status", 0, 0, "loaded"),
        ("status", 113, 1, "not loaded"),
    ],
)
def test_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    returncode: int,
    exit_code: int,
    text: str,
) -> None:
    run = FakeLaunchctl(returncode)
    monkeypatch.setattr(agent, "_agent", lambda: make_agent(tmp_path, run))

    result = CliRunner().invoke(cli.app, ["agent", command])

    assert result.exit_code == exit_code, result.output
    assert text in result.output


def test_cli_off_macos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    linux = make_agent(tmp_path, FakeLaunchctl(), platform="linux")
    monkeypatch.setattr(agent, "_agent", lambda: linux)

    for command in ("install", "uninstall", "status"):
        result = CliRunner().invoke(cli.app, ["agent", command])
        assert result.exit_code == 1
        assert "macOS" in result.output


def test_identity_from_older_rows() -> None:
    stored = {
        "idp": "github",
        "subject": "583231",
        "login": "octocat",
        "email": "",
        "tenant": "",
        "orgs": ["acme"],
    }

    identity = Identity.from_dict(stored)

    assert identity.key == "github:583231"
    assert identity.to_dict() == {
        "idp": "github",
        "subject": "583231",
        "login": "octocat",
        "email": "",
    }
