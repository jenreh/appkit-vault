"""`appkit-vault doctor`: what works, what is missing, for the vault and containers."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import agent, cli
from appkit_vault.agent import doctor
from appkit_vault.agent.container_dns import DnsRuleState
from appkit_vault.agent.doctor import Check


class FakeDns:
    def __init__(self, state: DnsRuleState) -> None:
        self._state = state

    def state(self) -> DnsRuleState:
        return self._state


ACTIVE = FakeDns(DnsRuleState(True, True, True))
MISSING = FakeDns(DnsRuleState(False, False, False))


def labels(checks: list[Check]) -> dict[str, Check]:
    return {check.label: check for check in checks}


class TestWslConfig:
    def test_no_file(self, tmp_path: Path) -> None:
        assert doctor.wsl_mirrored(tmp_path / ".wslconfig") is False

    @pytest.mark.parametrize(
        ("text", "mirrored"),
        [
            ("[wsl2]\nnetworkingMode=mirrored\n", True),
            ("﻿[wsl2]\r\nnetworkingMode = Mirrored\r\n", True),
            ("[wsl2]\nnetworkingMode=nat\n", False),
            ("[experimental]\nnetworkingMode=mirrored\n", False),
            ("networkingMode=mirrored\n", False),
            ("[wsl2]\nmemory=4GB\nmemory=8GB\n", False),
        ],
    )
    def test_mode(self, tmp_path: Path, text: str, mirrored: bool) -> None:
        config = tmp_path / ".wslconfig"
        config.write_text(text, encoding="utf-8")

        assert doctor.wsl_mirrored(config) is mirrored


class TestContainerChecks:
    def test_macos_with_rule(self, tmp_path: Path) -> None:
        checks = labels(doctor.container_checks("darwin", ACTIVE, tmp_path))

        assert set(checks) == {
            "Docker Desktop / OrbStack",
            "Podman",
            "Apple Container",
        }
        assert all(check.ok for check in checks.values())
        assert "host.container.internal" in checks["Apple Container"].detail

    def test_macos_without_rule(self, tmp_path: Path) -> None:
        check = labels(doctor.container_checks("darwin", MISSING, tmp_path))[
            "Apple Container"
        ]

        assert not check.ok
        assert not check.required
        assert "agent install --container-dns" in check.detail
        assert "no resolver domain" in check.detail

    def test_windows_without_mirrored_mode(self, tmp_path: Path) -> None:
        checks = labels(doctor.container_checks("win32", None, tmp_path / "missing"))

        wsl = checks["Docker Engine in WSL2"]
        assert not wsl.ok
        assert "networkingMode=mirrored" in wsl.detail
        assert checks["Docker Desktop"].ok
        assert checks["Podman"].ok

    def test_windows_with_mirrored_mode(self, tmp_path: Path) -> None:
        config = tmp_path / ".wslconfig"
        config.write_text("[wsl2]\nnetworkingMode=mirrored\n", encoding="utf-8")

        wsl = labels(doctor.container_checks("win32", None, config))[
            "Docker Engine in WSL2"
        ]

        assert wsl.ok
        assert "--network host" in wsl.detail

    def test_linux(self, tmp_path: Path) -> None:
        checks = doctor.container_checks("linux", None, tmp_path)

        assert [check.label for check in checks] == ["Docker Engine / Podman"]
        assert "--network host" in checks[0].detail


class TestVaultChecks:
    def test_all_good(self, tmp_path: Path) -> None:
        ca = tmp_path / "ca.pem"
        ca.write_text("pem")

        checks = doctor.vault_checks(running=True, health_error=None, ca=ca)

        assert all(check.ok and check.required for check in checks)

    def test_problems(self, tmp_path: Path) -> None:
        checks = labels(
            doctor.vault_checks(
                running=False, health_error="ConnectError", ca=tmp_path / "ca.pem"
            )
        )

        assert not checks["Background service"].ok
        assert "agent install" in checks["Background service"].detail
        assert checks["HTTPS"].detail == "no answer (ConnectError)"
        assert not checks["CA certificate"].ok


def test_render() -> None:
    assert doctor.render(Check("HTTPS", True, "ok", required=True)) == "ok    HTTPS: ok"
    assert doctor.render(Check("A", False, "x", required=True)) == "FAIL  A: x"
    assert doctor.render(Check("A", False, "x")) == "warn  A: x"


class FakeService:
    def __init__(self, running: bool = True, error: str = "") -> None:
        self.running = running
        self.error = error

    def is_running(self) -> bool:
        if self.error:
            raise RuntimeError(self.error)
        return self.running


class TestCli:
    @pytest.fixture(autouse=True)
    def macos(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        monkeypatch.setattr(cli.sys, "platform", "darwin")
        monkeypatch.setattr(agent, "container_dns_for", lambda: MISSING)
        monkeypatch.setenv("VAULT_CERTS_DIR", str(tmp_path / "certs"))
        monkeypatch.setenv("VAULT_DATA_DIR", str(tmp_path / "data"))
        monkeypatch.setenv("VAULT_KEYS_DIR", str(tmp_path / "keys"))

    def test_healthy_vault_with_warnings_exits_zero(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        (tmp_path / "certs").mkdir()
        (tmp_path / "certs" / "ca.pem").write_text("pem")
        monkeypatch.setattr(agent, "service_for", FakeService)
        monkeypatch.setattr(cli, "_health_error", lambda _ca, _port: None)

        result = CliRunner().invoke(cli.app, ["doctor"])

        assert result.exit_code == 0, result.output
        assert "ok    Background service: running" in result.output
        assert "warn  Apple Container:" in result.output

    def test_stopped_vault_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(agent, "service_for", lambda: FakeService(running=False))
        monkeypatch.setattr(cli, "_health_error", lambda _ca, _port: "ConnectError")

        result = CliRunner().invoke(cli.app, ["doctor"])

        assert result.exit_code == 1
        assert "FAIL  Background service" in result.output
        assert "FAIL  HTTPS: no answer (ConnectError)" in result.output

    def test_unsupported_platform_service(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            agent, "service_for", lambda: FakeService(error="No background service")
        )
        monkeypatch.setattr(cli, "_health_error", lambda _ca, _port: None)

        result = CliRunner().invoke(cli.app, ["doctor"])

        assert result.exit_code == 1
        assert "No background service" in result.output

    def test_bad_setting_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def broken() -> None:
            raise ValueError("container_dns_ip: not an IPv4 address")

        monkeypatch.setattr(agent, "service_for", FakeService)
        monkeypatch.setattr(agent, "container_dns_for", broken)
        monkeypatch.setattr(cli, "_health_error", lambda _ca, _port: None)

        result = CliRunner().invoke(cli.app, ["doctor"])

        assert result.exit_code == 1
        assert "container_dns_ip" in result.output
