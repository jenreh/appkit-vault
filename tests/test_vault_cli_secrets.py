"""`appkit-vault add | update | delete | list` on the local store."""

import io
from pathlib import Path

import pytest
from typer.testing import CliRunner

from appkit_vault import cli
from appkit_vault.config import VaultSettings
from appkit_vault.factory import open_store
from appkit_vault.storage.secrets import NotFoundError, SecretService

pytestmark = pytest.mark.usefixtures("each_store")


def _service(base: Path) -> SecretService:
    settings = VaultSettings(
        data_dir=base / "data", keys_dir=base / "keys", certs_dir=base / "certs"
    )
    return SecretService(*open_store(settings))


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """A data folder with an initialized secret store."""
    _service(tmp_path)
    return tmp_path


def _run(store: Path, *args: str, value: str | None = None) -> tuple[int, str]:
    result = CliRunner().invoke(cli.app, [*args, "--data-dir", str(store)], input=value)
    return result.exit_code, result.output


class TestAdd:
    def test_value_from_stdin(self, store: Path) -> None:
        code, output = _run(store, "add", "db-password", value="s3cret\n")

        assert code == 0, output
        assert "s3cret" not in output
        assert _service(store).get("db-password").value == "s3cret"

    def test_content_type(self, store: Path) -> None:
        _run(store, "add", "db", "--content-type", "text/plain", value="v")

        assert _service(store).get("db").properties.content_type == "text/plain"

    def test_existing_name_is_refused(self, store: Path) -> None:
        _run(store, "add", "db", value="one")

        code, output = _run(store, "add", "db", value="two")

        assert code == 1
        assert "exists" in output
        assert _service(store).get("db").value == "one"

    def test_empty_value_is_refused(self, store: Path) -> None:
        code, output = _run(store, "add", "db", value="\n")

        assert code == 1
        assert "empty" in output

    def test_invalid_name_is_refused(self, store: Path) -> None:
        code, _ = _run(store, "add", "no_underscores", value="v")

        assert code == 1


class TestUpdate:
    def test_adds_a_version_and_keeps_properties(self, store: Path) -> None:
        _run(store, "add", "db", "--content-type", "text/plain", value="one")

        code, output = _run(store, "update", "db", value="two")

        assert code == 0, output
        service = _service(store)
        assert service.get("db").value == "two"
        assert service.get("db").properties.content_type == "text/plain"
        assert len(service.list_versions("db")) == 2

    def test_missing_secret(self, store: Path) -> None:
        code, output = _run(store, "update", "db", value="two")

        assert code == 1
        assert "not found" in output


class TestDelete:
    def test_soft_deletes(self, store: Path) -> None:
        _run(store, "add", "db", value="one")

        code, output = _run(store, "delete", "db")

        assert code == 0, output
        service = _service(store)
        assert [r.name for r in service.list_deleted()] == ["db"]
        with pytest.raises(NotFoundError):
            service.get("db")

    def test_missing_secret(self, store: Path) -> None:
        code, _ = _run(store, "delete", "db")

        assert code == 1


class TestList:
    def test_names_without_values(self, store: Path) -> None:
        _run(store, "add", "b", value="value-b")
        _run(store, "add", "a", value="value-a")

        code, output = _run(store, "list")

        assert code == 0, output
        assert output.splitlines() == ["a", "b"]

    def test_empty_store(self, store: Path) -> None:
        code, output = _run(store, "list")

        assert code == 0
        assert output == ""


def test_without_a_store(tmp_path: Path) -> None:
    code, output = _run(tmp_path, "list")

    assert code == 1
    assert "No secret store" in output


def test_prompts_for_a_hidden_value_on_a_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Terminal(io.StringIO):
        def isatty(self) -> bool:
            return True

    asked: dict[str, object] = {}

    def fake_prompt(text: str, **kwargs: object) -> str:
        asked.update(kwargs, text=text)
        return "typed"

    monkeypatch.setattr(cli.sys, "stdin", Terminal())
    monkeypatch.setattr(cli.typer, "prompt", fake_prompt)

    assert cli._read_value() == "typed"
    assert asked["hide_input"] is True
    assert "confirmation_prompt" not in asked
