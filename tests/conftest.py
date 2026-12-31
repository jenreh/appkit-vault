import os
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool
from vault_testkit import Vault

from appkit_vault.config import VaultSettings


@pytest.fixture(autouse=True)
def _no_user_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's vault.env and keychain out of the tests."""
    config = cast("dict[str, Any]", VaultSettings.model_config)
    monkeypatch.setitem(config, "env_file", None)
    # Never touch the developer's login keychain.
    monkeypatch.setenv("VAULT_PASSPHRASE_STORE", "file")
    monkeypatch.delenv("VAULT_DATABASE_URL", raising=False)


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    return Vault(tmp_path)


@pytest.fixture(scope="session")
def postgres_database() -> Generator[URL]:
    """An empty database for this run, on the server of `TEST_POSTGRES_URL`."""
    server = os.environ.get("TEST_POSTGRES_URL")
    if not server:
        pytest.skip("TEST_POSTGRES_URL is not set")
    name = f"vault_test_{uuid.uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        connection.exec_driver_sql(f"CREATE DATABASE {name}")
    yield admin.url.set(database=name)
    with admin.connect() as connection:
        connection.exec_driver_sql(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def postgres(postgres_database: URL, monkeypatch: pytest.MonkeyPatch) -> str:
    """The URL of a database without a vault; `VaultSettings` uses it, too."""
    engine = create_engine(postgres_database, poolclass=NullPool)
    with engine.begin() as connection:
        # Pooled connections of the last test would block the DROP.
        connection.exec_driver_sql(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = current_database() AND pid <> pg_backend_pid()"
        )
        connection.exec_driver_sql("DROP SCHEMA IF EXISTS vault CASCADE")
    url = postgres_database.render_as_string(hide_password=False)
    monkeypatch.setenv("VAULT_DATABASE_URL", url)
    return url


@pytest.fixture(params=["sqlite", "postgres"])
def each_store(request: pytest.FixtureRequest) -> str:
    """Runs a test on SQLite and on PostgreSQL."""
    if request.param == "postgres":
        request.getfixturevalue("postgres")
    return request.param
