"""One engine per kind of database; both run write transactions one by one.

SQLite takes its write lock with `BEGIN IMMEDIATE`. PostgreSQL takes an advisory
lock at the start of each transaction. So read-then-write steps cannot interleave.
"""

from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any, Protocol

from sqlalchemy import Connection, Engine, create_engine, event, inspect, make_url
from sqlalchemy.exc import ArgumentError, NoSuchModuleError
from sqlalchemy.schema import CreateSchema

from appkit_vault.files import ensure_dir, file_lock
from appkit_vault.storage.models import MetaRow

SCHEMA = "vault"
# Any two numbers that nothing else in the database uses for advisory locks.
_TRANSACTION_LOCK = 0x61707661
_KEY_LOCK = _TRANSACTION_LOCK + 1


class StoreError(Exception):
    """The database of the vault cannot be used."""


class Backend(Protocol):
    engine: Engine

    def exists(self) -> bool:
        """Whether there is a vault; creates nothing."""

    def has_tables(self, connection: Connection) -> bool: ...

    def prepare(self) -> None:
        """Create what the tables live in, unless it exists."""

    def key_lock(self, keys_dir: Path) -> AbstractContextManager[None]:
        """Context manager: one process at a time changes the passphrase."""


class SqliteBackend:
    def __init__(self, path: Path) -> None:
        self._path = path
        self.engine = create_engine(
            f"sqlite:///{path}",
            connect_args={"check_same_thread": False, "timeout": 30},
        )

        @event.listens_for(self.engine, "connect")
        def _on_connect(connection: Any, _record: Any) -> None:
            connection.isolation_level = None
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            # Overwrite purged rows instead of leaving them in free pages.
            cursor.execute("PRAGMA secure_delete=ON")
            cursor.close()

        @event.listens_for(self.engine, "begin")
        def _on_begin(connection: Connection) -> None:
            connection.exec_driver_sql("BEGIN IMMEDIATE")

    def exists(self) -> bool:
        return self._path.is_file()

    def has_tables(self, connection: Connection) -> bool:
        return inspect(connection).has_table(MetaRow.__tablename__)

    def prepare(self) -> None:
        ensure_dir(self._path.parent)
        self._path.touch(mode=0o600, exist_ok=True)

    @contextmanager
    def key_lock(self, keys_dir: Path) -> Generator[None]:
        with file_lock(ensure_dir(keys_dir) / ".lock"):
            yield


class PostgresBackend:
    def __init__(self, url: str) -> None:
        self.engine = _postgres_engine(url)

        @event.listens_for(self.engine, "begin")
        def _on_begin(connection: Connection) -> None:
            connection.exec_driver_sql(
                f"SELECT pg_advisory_xact_lock({_TRANSACTION_LOCK})"
            )

    def exists(self) -> bool:
        with self.engine.connect() as connection:
            return self.has_tables(connection)

    def has_tables(self, connection: Connection) -> bool:
        return inspect(connection).has_table(MetaRow.__tablename__, schema=SCHEMA)

    def prepare(self) -> None:
        with self.engine.begin() as connection:
            if SCHEMA not in inspect(connection).get_schema_names():
                connection.execute(CreateSchema(SCHEMA))

    @contextmanager
    def key_lock(self, keys_dir: Path) -> Generator[None]:  # noqa: ARG002
        options = {"isolation_level": "AUTOCOMMIT"}
        with self.engine.connect().execution_options(**options) as connection:
            connection.exec_driver_sql(f"SELECT pg_advisory_lock({_KEY_LOCK})")
            try:
                yield
            finally:
                connection.exec_driver_sql(f"SELECT pg_advisory_unlock({_KEY_LOCK})")


def _postgres_engine(url: str) -> Engine:
    try:
        parsed = make_url(url)
        if parsed.get_backend_name() != "postgresql":
            raise StoreError("VAULT_DATABASE_URL has to be a PostgreSQL URL.")
        return create_engine(
            parsed.set(drivername="postgresql+psycopg"),
            isolation_level="READ COMMITTED",
            pool_pre_ping=True,
            execution_options={"schema_translate_map": {None: SCHEMA}},
            hide_parameters=True,
        )
    except ArgumentError, NoSuchModuleError:
        # The message of these errors repeats the URL with its password.
        raise StoreError("VAULT_DATABASE_URL is not a valid PostgreSQL URL.") from None
    except ImportError as exc:
        raise StoreError(
            "PostgreSQL needs the package extra: appkit-vault[postgres]."
        ) from exc
