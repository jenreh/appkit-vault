"""The database of the vault and the few rows that are not secrets."""

import logging
from collections.abc import Callable, Generator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from sqlalchemy import Connection
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from appkit_vault.crypto.envelope import WrappedKey
from appkit_vault.storage.engines import (
    Backend,
    PostgresBackend,
    SqliteBackend,
    StoreError,
)
from appkit_vault.storage.models import Base, MetaRow

__all__ = ["Database", "StoreError"]

logger = logging.getLogger(__name__)

_DATA_KEY = "data_key"
_SCHEMA_VERSION = "schema_version"

UPGRADES: tuple[Callable[[Connection], None], ...] = ()
"""Changes to tables that exist already, oldest first. Never remove one."""


class Database:
    """A SQLite file (`Path`) or a PostgreSQL database (URL).

    With `create=False` nothing is created or upgraded, so read access is enough.
    """

    def __init__(self, source: Path | str, *, create: bool = True) -> None:
        self._backend: Backend = (
            SqliteBackend(source)
            if isinstance(source, Path)
            else PostgresBackend(source)
        )
        self._engine = self._backend.engine
        try:
            if create:
                self._backend.prepare()
                self._create_or_upgrade()
            elif not self._backend.exists():
                raise StoreError("No secret store yet; run `appkit-vault init`.")
            else:
                self._check_version(self._stored_version())
        except OperationalError as exc:
            raise StoreError(
                f"The vault cannot reach its database: {exc.orig}"
            ) from None

    def _create_or_upgrade(self) -> None:
        with self._engine.begin() as connection, Session(connection) as session:
            is_new = not self._backend.has_tables(connection)
            Base.metadata.create_all(connection)
            stored = len(UPGRADES) if is_new else self._version(session)
            self._check_version(stored)
            for upgrade in UPGRADES[stored:]:
                upgrade(connection)
            session.merge(MetaRow(key=_SCHEMA_VERSION, value=str(len(UPGRADES))))
            session.flush()

    def _stored_version(self) -> int:
        with self.session() as session:
            return self._version(session)

    @staticmethod
    def _version(session: Session) -> int:
        """How many upgrades ran; stores from before 0.5 have no entry."""
        row = session.get(MetaRow, _SCHEMA_VERSION)
        return int(row.value) if row else 0

    @staticmethod
    def _check_version(stored: int) -> None:
        if stored > len(UPGRADES):
            raise StoreError("The vault was written by a newer appkit-vault.")

    def key_lock(self, keys_dir: Path) -> AbstractContextManager[None]:
        """Held while the passphrase changes."""
        return self._backend.key_lock(keys_dir)

    @contextmanager
    def session(self) -> Generator[Session]:
        """One transaction: committed on success, rolled back on error."""
        with (
            Session(self._engine, expire_on_commit=False) as session,
            session.begin(),
        ):
            yield session

    def load_wrapped_key(self) -> WrappedKey | None:
        raw = self.get_meta(_DATA_KEY)
        return WrappedKey.from_json(raw) if raw else None

    def save_wrapped_key(self, wrapped: WrappedKey) -> None:
        self.set_meta(_DATA_KEY, wrapped.to_json())

    def get_meta(self, key: str) -> str | None:
        with self.session() as session:
            row = session.get(MetaRow, key)
            return row.value if row else None

    def claim_meta(self, key: str, value: str) -> str:
        """Store `value` unless `key` already has one; returns the stored value."""
        with self.session() as session:
            row = session.get(MetaRow, key)
            if row is not None:
                return row.value
            session.add(MetaRow(key=key, value=value))
            logger.info("Recorded %s", key)
            return value

    def set_meta(self, key: str, value: str) -> None:
        with self.session() as session:
            session.merge(MetaRow(key=key, value=value))
