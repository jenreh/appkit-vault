"""TLS bootstrap, settings and the `appkit-vault` command line."""

import ssl
import sys
from pathlib import Path
from typing import Any

import pytest
from cryptography import x509
from typer.testing import CliRunner
from vault_testkit import has_mode

from appkit_vault import cli
from appkit_vault.config import VaultSettings
from appkit_vault.tls import ensure_tls


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("VAULT_DATA_DIR", "VAULT_KEYS_DIR", "VAULT_CERTS_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("VAULT_IN_CONTAINER", raising=False)
    monkeypatch.setenv("VAULT_GITHUB_CLIENT_ID", "gh-client")
    return tmp_path


class TestTls:
    def test_certificate_is_usable_and_constrained(self, tmp_path: Path) -> None:
        files = ensure_tls(tmp_path / "keys", tmp_path / "certs", [])

        context = ssl.create_default_context(cafile=str(files.ca))
        context.load_cert_chain(files.certificate, files.key)
        leaf = x509.load_pem_x509_certificate(files.certificate.read_bytes())
        ca = x509.load_pem_x509_certificate(files.ca.read_bytes())
        names = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName)
        constraints = ca.extensions.get_extension_for_class(x509.NameConstraints)

        assert set(names.value.get_values_for_type(x509.DNSName)) == {
            "localhost",
            "host.container.internal",
            "host.docker.internal",
            "host.containers.internal",
        }
        assert constraints.critical
        assert has_mode(files.key, 0o400)
        assert has_mode(files.ca, 0o644)
        assert not list((tmp_path / "keys").rglob("ca.key"))

    def test_restart_keeps_the_ca(self, tmp_path: Path) -> None:
        first = ensure_tls(tmp_path / "keys", tmp_path / "certs", []).ca.read_bytes()
        (tmp_path / "certs" / "ca.pem").unlink()

        second = ensure_tls(tmp_path / "keys", tmp_path / "certs", []).ca.read_bytes()

        assert first == second

    def test_new_host_reissues(self, tmp_path: Path) -> None:
        first = ensure_tls(tmp_path / "keys", tmp_path / "certs", []).ca.read_bytes()

        files = ensure_tls(tmp_path / "keys", tmp_path / "certs", ["my-vault"])

        assert files.ca.read_bytes() != first


class TestSettings:
    def test_empty_values_are_unset(self, dirs: Path) -> None:
        settings = VaultSettings(github_client_id="", initial_passphrase="")

        assert settings.github_client_id is None
        assert settings.initial_passphrase is None

    def test_secrets_are_not_in_repr(self, dirs: Path) -> None:
        settings = VaultSettings(initial_passphrase="hush-2")

        assert "hush" not in repr(settings)

    def test_host_defaults(self, dirs: Path) -> None:
        settings = VaultSettings()

        assert settings.certs_dir == Path("~/.config/appkit/vault-certs").expanduser()
        assert settings.data_dir == Path("~/.config/appkit-vault/data").expanduser()

    @pytest.mark.parametrize(
        ("platform", "expected"),
        [("darwin", "keychain"), ("win32", "keychain"), ("linux", "file")],
    )
    def test_passphrase_store_defaults_to_the_system_keychain(
        self,
        dirs: Path,
        monkeypatch: pytest.MonkeyPatch,
        platform: str,
        expected: str,
    ) -> None:
        monkeypatch.delenv("VAULT_PASSPHRASE_STORE")
        monkeypatch.setattr("sys.platform", platform)

        assert VaultSettings().passphrase_store == expected

    def test_keychain_store_is_refused_on_linux(
        self, dirs: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("VAULT_PASSPHRASE_STORE", "keychain")
        monkeypatch.setattr("sys.platform", "linux")

        with pytest.raises(ValueError, match="macOS or Windows"):
            VaultSettings()

    def test_env_file(self, dirs: Path) -> None:
        env_file = dirs / "vault.env"
        env_file.write_text("VAULT_ALLOWED_PRINCIPALS=github:octocat\n")

        settings = VaultSettings(_env_file=env_file)  # type: ignore[call-arg]

        assert settings.allowed_principals == "github:octocat"


class TestCli:
    @pytest.fixture
    def served(self, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
        calls: dict[str, Any] = {}

        def fake_run(app: object, **kwargs: Any) -> None:
            calls.update(kwargs)

        monkeypatch.setattr(cli.uvicorn, "run", fake_run)
        monkeypatch.setattr(cli, "_in_container", lambda: False)
        return calls

    def test_serve_binds_loopback_with_tls(
        self, dirs: Path, served: dict[str, Any]
    ) -> None:
        result = CliRunner().invoke(
            cli.app, ["serve", "--data-dir", str(dirs / "vault")]
        )

        assert result.exit_code == 0, result.output
        assert served["host"] == "127.0.0.1"
        assert served["port"] == 8443
        assert served["proxy_headers"] is False
        assert served["access_log"] is False
        assert Path(served["ssl_certfile"]).is_file()
        assert (dirs / "vault" / "keys" / "passphrase").is_file()
        assert has_mode(dirs / "vault" / "keys", 0o700)

    @pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "::", "example.com"])  # noqa: S104
    def test_remote_host_refused(
        self, dirs: Path, served: dict[str, Any], host: str
    ) -> None:
        result = CliRunner().invoke(
            cli.app, ["serve", "--data-dir", str(dirs), "--host", host]
        )

        assert result.exit_code == 1
        assert "loopback" in result.output
        assert served == {}

    def test_any_host_inside_a_container(
        self,
        dirs: Path,
        served: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(cli, "_in_container", lambda: True)

        result = CliRunner().invoke(
            cli.app,
            ["serve", "--data-dir", str(dirs), "--host", "0.0.0.0"],  # noqa: S104
        )

        assert result.exit_code == 0, result.output
        assert served["host"] == "0.0.0.0"  # noqa: S104

    def test_serve_into_a_log_file(
        self,
        dirs: Path,
        served: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        targets: list[Path] = []
        monkeypatch.setattr(cli, "_log_to", targets.append)
        log = dirs / "logs" / "vault.log"

        result = CliRunner().invoke(
            cli.app, ["serve", "--data-dir", str(dirs), "--log-file", str(log)]
        )

        assert result.exit_code == 0, result.output
        assert targets == [log]

    def test_log_file_takes_all_output(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sys, "stdout", sys.stdout)
        monkeypatch.setattr(sys, "stderr", sys.stderr)
        log = tmp_path / "logs" / "vault.log"

        cli._log_to(log)
        sys.stderr.write("started\n")
        sys.stdout.write("served\n")
        sys.stdout.close()

        assert log.read_text() == "started\nserved\n"

    def test_container_detection(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VAULT_IN_CONTAINER", "1")

        assert cli._in_container("linux")

    def test_no_container_outside_linux(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Containers run Linux: on a Mac no variable may open a network bind.
        monkeypatch.setenv("VAULT_IN_CONTAINER", "1")

        assert not cli._in_container("darwin")

    def test_serve_without_provider(
        self,
        dirs: Path,
        served: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.delenv("VAULT_GITHUB_CLIENT_ID")

        result = CliRunner().invoke(cli.app, ["serve", "--data-dir", str(dirs)])

        assert result.exit_code == 1
        assert "VAULT_GITHUB_CLIENT_ID" in result.output

    def test_initial_passphrase_leaves_the_environment(
        self,
        dirs: Path,
        served: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("VAULT_INITIAL_PASSPHRASE", "first")

        CliRunner().invoke(cli.app, ["serve", "--data-dir", str(dirs)])

        assert "VAULT_INITIAL_PASSPHRASE" not in cli.os.environ

    def test_rotate_key(self, dirs: Path, served: dict[str, Any]) -> None:
        CliRunner().invoke(cli.app, ["serve", "--data-dir", str(dirs)])
        passphrase = dirs / "keys" / "passphrase"
        before = passphrase.read_text()

        result = CliRunner().invoke(cli.app, ["rotate-key", "--data-dir", str(dirs)])

        assert result.exit_code == 0, result.output
        assert passphrase.read_text() != before
        assert passphrase.read_text() not in result.output

    def test_rotate_key_without_a_store(self, dirs: Path) -> None:
        result = CliRunner().invoke(cli.app, ["rotate-key", "--data-dir", str(dirs)])

        assert result.exit_code == 1

    def test_healthcheck_fails_when_nothing_listens(self, dirs: Path) -> None:
        ensure_tls(dirs / "keys", dirs / "certs", [])

        result = CliRunner().invoke(
            cli.app, ["healthcheck", "--data-dir", str(dirs), "--port", "1"]
        )

        assert result.exit_code == 1
