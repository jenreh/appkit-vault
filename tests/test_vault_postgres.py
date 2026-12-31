"""What only the PostgreSQL store has to get right."""

import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool
from typer.testing import CliRunner
from vault_testkit import make_settings

from appkit_vault import cli
from appkit_vault.config import VaultSettings
from appkit_vault.crypto.keyring import KeyringError
from appkit_vault.factory import open_keyring, open_reader, open_store
from appkit_vault.storage import database as database_module
from appkit_vault.storage.database import Database, StoreError
from appkit_vault.storage.secrets import (
    MAX_TIMESTAMP,
    NotFoundError,
    SecretProperties,
    SecretService,
)

FIRST = "first-passphrase"
SECOND = "second-passphrase"


def _service(tmp_path: Path) -> SecretService:
    return SecretService(*open_store(make_settings(tmp_path)))


def _execute(url: str, statement: str) -> None:
    engine = create_engine(url, poolclass=NullPool)
    with engine.begin() as connection:
        connection.exec_driver_sql(statement)


@pytest.fixture
def passphrase_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "vault-passphrase"
    path.write_text(f"{FIRST}\n")
    monkeypatch.setenv("VAULT_PASSPHRASE_FILE", str(path))
    return path


class TestSchema:
    def test_tables_live_in_their_own_schema(
        self, tmp_path: Path, postgres: str
    ) -> None:
        _service(tmp_path).set("a", "b")

        engine = create_engine(postgres, poolclass=NullPool)
        with engine.connect() as connection:
            schemas = connection.exec_driver_sql(
                "SELECT DISTINCT table_schema FROM information_schema.tables "
                "WHERE table_name IN ('secrets', 'vault_meta')"
            )
            assert schemas.scalars().all() == ["vault"]

    def test_simultaneous_first_starts_share_one_key(
        self, tmp_path: Path, postgres: str, passphrase_file: Path
    ) -> None:
        with ThreadPoolExecutor(8) as pool:
            services = list(pool.map(_service, [tmp_path] * 8))

        services[0].set("a", "b")

        assert {service.get("a").value for service in services} == {"b"}

    def test_url_without_a_driver(self, tmp_path: Path, postgres: str) -> None:
        plain = postgres.replace("+psycopg", "")
        settings = make_settings(tmp_path, database_url=plain)

        SecretService(*open_store(settings)).set("a", "b")

        assert _service(tmp_path).get("a").value == "b"

    def test_unreachable_server_names_no_password(self, tmp_path: Path) -> None:
        password = secrets.token_hex(8)
        url = f"postgresql://vault:{password}@127.0.0.1:1/vault"
        settings = make_settings(tmp_path, database_url=url)

        with pytest.raises(StoreError, match="cannot reach") as error:
            open_store(settings)

        assert password not in str(error.value)
        assert password not in repr(settings)

    def test_other_databases_are_refused(self, tmp_path: Path) -> None:
        settings = make_settings(tmp_path, database_url="mysql://localhost/vault")

        with pytest.raises(StoreError, match="PostgreSQL"):
            open_store(settings)


@pytest.mark.usefixtures("each_store")
class TestEachStore:
    def test_last_possible_date(self, tmp_path: Path) -> None:
        service = _service(tmp_path)

        service.set("a", "b", SecretProperties(exp=MAX_TIMESTAMP))

        assert service.get("a").properties.exp == MAX_TIMESTAMP

    def test_parallel_writers_add_one_version_each(self, tmp_path: Path) -> None:
        service = _service(tmp_path)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda i: service.set("a", str(i)), range(24)))

        assert len(service.list_versions("a")) == 24

    def test_claim_meta_has_one_winner(self, tmp_path: Path) -> None:
        database = Database(make_settings(tmp_path).database_source)

        with ThreadPoolExecutor(8) as pool:
            values = set(pool.map(lambda i: database.claim_meta("k", str(i)), range(8)))

        assert len(values) == 1

    def test_simultaneous_rotations(self, tmp_path: Path) -> None:
        _service(tmp_path).set("a", "b")
        settings = make_settings(tmp_path)

        def rotate(_: int) -> None:
            open_keyring(settings, Database(settings.database_source)).rotate()

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(rotate, range(4)))

        assert _service(tmp_path).get("a").value == "b"

    def test_upgrades_run_once_and_only_on_old_stores(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        source = make_settings(tmp_path).database_source
        Database(source)
        ran: list[str] = []
        steps = (lambda _: ran.append("one"), lambda _: ran.append("two"))
        monkeypatch.setattr(database_module, "UPGRADES", steps)

        for _ in range(2):
            Database(source)

        assert ran == ["one", "two"]

    def test_a_new_store_needs_no_upgrade(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        ran: list[str] = []
        monkeypatch.setattr(database_module, "UPGRADES", (lambda _: ran.append("one"),))

        Database(make_settings(tmp_path).database_source)

        assert ran == []

    def test_store_of_a_newer_version_is_refused(self, tmp_path: Path) -> None:
        database = Database(make_settings(tmp_path).database_source)
        database.set_meta("schema_version", "999")

        with pytest.raises(StoreError, match="newer"):
            Database(make_settings(tmp_path).database_source)


@pytest.mark.usefixtures("each_store")
class TestGivenPassphrase:
    def test_from_a_file(self, tmp_path: Path, passphrase_file: Path) -> None:
        _service(tmp_path).set("a", "b")

        assert _service(tmp_path).get("a").value == "b"
        assert not (tmp_path / "keys" / "passphrase").exists()

    def test_from_the_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("VAULT_PASSPHRASE", FIRST)
        _service(tmp_path).set("a", "b")

        assert _service(tmp_path).get("a").value == "b"

    def test_wrong_passphrase(self, tmp_path: Path, passphrase_file: Path) -> None:
        _service(tmp_path)
        passphrase_file.write_text(SECOND)

        with pytest.raises(KeyringError, match="passphrase is wrong") as error:
            _service(tmp_path)

        assert SECOND not in str(error.value)


class TestPassphraseSettings:
    def test_both_are_refused(
        self, passphrase_file: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("VAULT_PASSPHRASE", SECOND)

        with pytest.raises(ValueError, match="only one of") as error:
            VaultSettings()

        assert SECOND not in str(error.value)

    @pytest.mark.parametrize("content", [None, "", " \n"])
    def test_missing_or_empty_file(
        self, tmp_path: Path, passphrase_file: Path, content: str | None
    ) -> None:
        if content is None:
            passphrase_file.unlink()
        else:
            passphrase_file.write_text(content)

        with pytest.raises(KeyringError, match="VAULT_PASSPHRASE_FILE"):
            _service(tmp_path)

    def test_value_is_hidden(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("VAULT_PASSPHRASE", SECOND)

        assert SECOND not in repr(VaultSettings())


@pytest.mark.usefixtures("each_store")
class TestRotateWithAGivenPassphrase:
    @pytest.fixture
    def new_file(self, tmp_path: Path) -> Path:
        path = tmp_path / "new-passphrase"
        path.write_text(SECOND)
        return path

    def _rotate(self, tmp_path: Path, *args: str) -> tuple[int, str]:
        result = CliRunner().invoke(
            cli.app, ["rotate-key", "--data-dir", str(tmp_path), *args]
        )
        return result.exit_code, result.output

    def test_new_passphrase_opens_the_vault(
        self, tmp_path: Path, passphrase_file: Path, new_file: Path
    ) -> None:
        _service(tmp_path).set("a", "b")

        code, output = self._rotate(tmp_path, "--new-passphrase-file", str(new_file))

        assert code == 0, output
        assert SECOND not in output
        with pytest.raises(KeyringError):
            _service(tmp_path)
        passphrase_file.write_text(SECOND)
        assert _service(tmp_path).get("a").value == "b"

    def test_a_second_run_changes_nothing(
        self, tmp_path: Path, passphrase_file: Path, new_file: Path
    ) -> None:
        _service(tmp_path).set("a", "b")
        self._rotate(tmp_path, "--new-passphrase-file", str(new_file))

        code, output = self._rotate(tmp_path, "--new-passphrase-file", str(new_file))

        assert code == 0, output
        passphrase_file.write_text(SECOND)
        assert _service(tmp_path).get("a").value == "b"

    def test_abort_before_the_commit_keeps_the_old_one(
        self,
        tmp_path: Path,
        passphrase_file: Path,
        new_file: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        _service(tmp_path).set("a", "b")

        def fail(*_: object) -> None:
            raise OSError("connection lost")

        with monkeypatch.context() as patch:
            patch.setattr(Database, "save_wrapped_key", fail)
            code, _ = self._rotate(tmp_path, "--new-passphrase-file", str(new_file))

        assert code == 1
        assert _service(tmp_path).get("a").value == "b"

    def test_needs_the_new_file(self, tmp_path: Path, passphrase_file: Path) -> None:
        _service(tmp_path)

        code, output = self._rotate(tmp_path)

        assert code == 1
        assert "--new-passphrase-file" in output

    def test_new_file_without_a_given_passphrase(
        self, tmp_path: Path, new_file: Path
    ) -> None:
        _service(tmp_path)

        code, output = self._rotate(tmp_path, "--new-passphrase-file", str(new_file))

        assert code == 1
        assert "VAULT_PASSPHRASE_FILE" in output


@pytest.mark.usefixtures("each_store")
class TestInit:
    def test_creates_the_store_once(self, tmp_path: Path) -> None:
        args = ["init", "--data-dir", str(tmp_path)]

        assert CliRunner().invoke(cli.app, args).exit_code == 0
        _service(tmp_path).set("a", "b")
        assert CliRunner().invoke(cli.app, args).exit_code == 0

        assert _service(tmp_path).get("a").value == "b"


@pytest.mark.usefixtures("each_store")
class TestReader:
    def test_reads_values_and_names(
        self, tmp_path: Path, passphrase_file: Path
    ) -> None:
        _service(tmp_path).set("evernote-key", "value")

        reader = open_reader(make_settings(tmp_path))

        assert reader.get("evernote-key") == "value"
        assert reader.names() == ["evernote-key"]
        with pytest.raises(NotFoundError):
            reader.get("missing")

    def test_missing_store_is_not_created(
        self, tmp_path: Path, passphrase_file: Path
    ) -> None:
        for _ in range(2):
            with pytest.raises(StoreError, match="appkit-vault init"):
                open_reader(make_settings(tmp_path))

        assert not (tmp_path / "data").exists()

    def test_wrong_passphrase(self, tmp_path: Path, passphrase_file: Path) -> None:
        _service(tmp_path)
        passphrase_file.write_text(SECOND)

        with pytest.raises(KeyringError, match="passphrase is wrong"):
            open_reader(make_settings(tmp_path))


def test_reader_needs_only_read_access(
    tmp_path: Path, postgres: str, passphrase_file: Path
) -> None:
    _service(tmp_path).set("a", "b")
    role = "vault_test_reader"
    _execute(postgres, f"DROP ROLE IF EXISTS {role}")
    _execute(postgres, f"CREATE ROLE {role}")
    _execute(postgres, f"GRANT USAGE ON SCHEMA vault TO {role}")
    _execute(postgres, f"GRANT SELECT ON ALL TABLES IN SCHEMA vault TO {role}")
    as_reader = f"{postgres}?options=-crole%3D{role}"
    try:
        reader = open_reader(make_settings(tmp_path, database_url=as_reader))

        assert reader.get("a") == "b"
    finally:
        _execute(postgres, f"DROP OWNED BY {role}")
        _execute(postgres, f"DROP ROLE {role}")
