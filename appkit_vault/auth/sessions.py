"""Server side sessions of the web interface."""

import secrets
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import delete

from appkit_vault.auth.identity import AccessPolicy, Identity
from appkit_vault.auth.tokens import digest
from appkit_vault.storage.database import Database
from appkit_vault.storage.models import UiSessionRow

IDLE_TIMEOUT = 8 * 3600


@dataclass(frozen=True)
class UiSession:
    identity: Identity
    csrf: str


class UiSessions:
    def __init__(
        self, database: Database, access: AccessPolicy, clock: Callable[[], float]
    ) -> None:
        self._database = database
        self._access = access
        self._clock = clock

    def create(self, identity: Identity) -> str:
        """Start a session and return the id that goes into the cookie."""
        session_id = secrets.token_urlsafe(32)
        now = int(self._clock())
        with self._database.session() as session:
            session.execute(
                delete(UiSessionRow).where(UiSessionRow.last_seen < now - IDLE_TIMEOUT)
            )
            session.add(
                UiSessionRow(
                    id_hash=digest(session_id),
                    identity=identity.to_dict(),
                    csrf=secrets.token_urlsafe(32),
                    last_seen=now,
                )
            )
        return session_id

    def resolve(self, session_id: str | None) -> UiSession | None:
        if not session_id:
            return None
        now = int(self._clock())
        with self._database.session() as session:
            row = session.get(UiSessionRow, digest(session_id))
            if row is None:
                return None
            if row.last_seen < now - IDLE_TIMEOUT:
                session.delete(row)
                return None
            row.last_seen = now
            found = UiSession(Identity.from_dict(row.identity), row.csrf)
        return found if self._access.is_allowed(found.identity) else None

    def delete(self, session_id: str) -> None:
        with self._database.session() as session:
            session.execute(
                delete(UiSessionRow).where(UiSessionRow.id_hash == digest(session_id))
            )
