"""`appkit-vault trust`: let the browsers of this system accept the certificate."""

import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import cli
from appkit_vault.trust import trust_ca


class FakeRun:
    """Records the commands; `failing` names the certutil/security verbs that fail."""

    def __init__(self, *failing: str, missing: bool = False) -> None:
        self.commands: list[list[str]] = []
        self._failing = set(failing)
        self._missing = missing

    def __call__(self, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if self._missing:
            raise FileNotFoundError(command[0])
        self.commands.append(list(command))
        code = 1 if self._failing.intersection(command) else 0
        return subprocess.CompletedProcess(list(command), code, "denied", "")


@pytest.fixture
def ca(tmp_path: Path) -> Path:
    path = tmp_path / "ca.pem"
    path.write_text("pem")
    return path


class TestMacos:
    def test_adds_to_the_login_keychain_for_tls_only(
        self, tmp_path: Path, ca: Path
    ) -> None:
        run = FakeRun()

        trust_ca(ca, platform="darwin", home=tmp_path, run=run)

        keychain = tmp_path / "Library" / "Keychains" / "login.keychain-db"
        assert run.commands == [
            [
                "security",
                "add-trusted-cert",
                "-r",
                "trustRoot",
                "-p",
                "ssl",
                "-k",
                str(keychain),
                str(ca),
            ]
        ]

    def test_refused_by_the_system(self, tmp_path: Path, ca: Path) -> None:
        run = FakeRun("add-trusted-cert")

        with pytest.raises(RuntimeError, match="denied"):
            trust_ca(ca, platform="darwin", home=tmp_path, run=run)


class TestWindows:
    def test_adds_to_the_root_store_of_the_user(self, tmp_path: Path, ca: Path) -> None:
        run = FakeRun()

        trust_ca(ca, platform="win32", home=tmp_path, run=run)

        assert run.commands == [["certutil", "-user", "-addstore", "Root", str(ca)]]


class TestLinux:
    def test_replaces_the_entry_in_the_nss_database(
        self, tmp_path: Path, ca: Path
    ) -> None:
        database = tmp_path / ".pki" / "nssdb"
        database.mkdir(parents=True)
        (database / "cert9.db").touch()
        run = FakeRun("-D")  # nothing to delete on the first run

        trust_ca(ca, platform="linux", home=tmp_path, run=run)

        store = ["certutil", "-d", f"sql:{database}"]
        assert run.commands == [
            [*store, "-D", "-n", "appkit-vault"],
            [*store, "-A", "-t", "C,,", "-n", "appkit-vault", "-i", str(ca)],
        ]

    def test_creates_a_missing_database(self, tmp_path: Path, ca: Path) -> None:
        run = FakeRun()

        trust_ca(ca, platform="linux", home=tmp_path, run=run)

        database = tmp_path / ".pki" / "nssdb"
        assert database.is_dir()
        assert run.commands[0] == [
            "certutil",
            "-d",
            f"sql:{database}",
            "-N",
            "--empty-password",
        ]

    def test_without_certutil_names_the_packages(
        self, tmp_path: Path, ca: Path
    ) -> None:
        with pytest.raises(RuntimeError, match="libnss3-tools"):
            trust_ca(ca, platform="linux", home=tmp_path, run=FakeRun(missing=True))


def test_missing_certificate(tmp_path: Path) -> None:
    run = FakeRun()

    with pytest.raises(RuntimeError, match="start the vault once"):
        trust_ca(tmp_path / "ca.pem", platform="darwin", home=tmp_path, run=run)

    assert run.commands == []


class TestCommand:
    def test_trusts_the_ca_of_the_data_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        trusted: list[Path] = []

        def fake_trust(ca: Path) -> str:
            trusted.append(ca)
            return "Restart the browser."

        monkeypatch.setattr(cli, "trust_ca", fake_trust)

        result = CliRunner().invoke(cli.app, ["trust", "--data-dir", str(tmp_path)])

        assert result.exit_code == 0, result.output
        assert trusted == [tmp_path / "certs" / "ca.pem"]
        assert "Restart the browser." in result.output

    def test_reports_a_failure(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_trust(ca: Path) -> str:
            raise RuntimeError("security add-trusted-cert failed: denied")

        monkeypatch.setattr(cli, "trust_ca", fake_trust)

        result = CliRunner().invoke(cli.app, ["trust", "--data-dir", str(tmp_path)])

        assert result.exit_code == 1
        assert "denied" in result.output
