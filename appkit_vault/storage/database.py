"""SQLite engine and the few rows that are not secrets."""

import logging
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session

from appkit_vault.crypto.envelope import WrappedKey
from appkit_vault.files import ensure_dir
from appkit_vault.storage.models import Base, MetaRow

logger = logging.getLogger(__name__)

_DATA_KEY = "data_key"


def _create_engine(path: Path) -> Engine:
    engine = create_engine(
        f"sqlite:///{path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _on_connect(connection: Any, _record: Any) -> None:
        connection.isolation_level = None
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        # Overwrite purged rows instead of leaving them in free pages.
        cursor.execute("PRAGMA secure_delete=ON")
        cursor.close()

    # Take the write lock up front, so read-then-write steps cannot interleave.
    @event.listens_for(engine, "begin")
    def _on_begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


class Database:
    def __init__(self, path: Path) -> None:
        ensure_dir(path.parent)
        path.touch(mode=0o600, exist_ok=True)
        self._engine = _create_engine(path)
        Base.metadata.create_all(self._engine)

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
