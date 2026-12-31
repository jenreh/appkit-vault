"""Shell completion for `appkit-vault`."""

from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import cli
from appkit_vault.config import VaultSettings
from appkit_vault.factory import open_store
from appkit_vault.storage.secrets import SecretService

pytestmark = pytest.mark.usefixtures("each_store")


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """A store with two live secrets and one deleted secret."""
    settings = VaultSettings(
        data_dir=tmp_path / "data",
        keys_dir=tmp_path / "keys",
        certs_dir=tmp_path / "certs",
    )
    service = SecretService(*open_store(settings))
    for name in ("db-password", "db-user", "api-key"):
        service.create(name, "value")
    service.delete("api-key")
    return tmp_path


def _complete(words: str) -> str:
    env = {"_APPKIT_VAULT_COMPLETE": "complete_zsh", "_TYPER_COMPLETE_ARGS": words}
    result = CliRunner().invoke(cli.app, [], env=env, prog_name="appkit-vault")
    return result.output


@pytest.mark.parametrize("command", ["update", "delete"])
def test_secret_names_complete(store: Path, command: str) -> None:
    output = _complete(f"appkit-vault {command} --data-dir {store.as_posix()} db")

    assert "db-password" in output
    assert "db-user" in output
    assert "api-key" not in output
    assert "value" not in output


def test_add_does_not_offer_existing_names(store: Path) -> None:
    assert "db-password" not in _complete(
        f"appkit-vault add --data-dir {store.as_posix()} db"
    )


def test_commands_complete() -> None:
    output = _complete("appkit-vault ")

    for command in ("add", "update", "delete", "list", "serve", "agent"):
        assert command in output


def test_no_store_completes_nothing_and_creates_nothing(tmp_path: Path) -> None:
    output = _complete(f"appkit-vault delete --data-dir {tmp_path.as_posix()} ")

    assert "Error" not in output
    assert not (tmp_path / "data").exists()


def test_a_missing_data_dir_is_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "typo"

    _complete(f"appkit-vault delete --data-dir {missing.as_posix()} ")

    assert not missing.exists()


def test_show_completion_script(monkeypatch: pytest.MonkeyPatch) -> None:
    # Takes the shell as a value instead of asking the parent process.
    monkeypatch.setenv("_TYPER_COMPLETE_TEST_DISABLE_SHELL_DETECTION", "1")

    result = CliRunner().invoke(
        cli.app, ["--show-completion", "zsh"], prog_name="appkit-vault"
    )

    assert result.exit_code == 0, result.output
    assert "_APPKIT_VAULT_COMPLETE" in result.output
