"""Who logged in, and who may."""

import logging
from dataclasses import asdict, dataclass, fields
from typing import Any

from appkit_vault.storage.database import Database
from appkit_vault.storage.models import MetaRow

logger = logging.getLogger(__name__)

_OWNER = "owner"
_KIND = "github"


@dataclass(frozen=True)
class Identity:
    idp: str
    subject: str
    login: str
    email: str = ""

    @property
    def key(self) -> str:
        """Stable id at the provider; names can be changed, this cannot."""
        return f"{self.idp}:{self.subject}"

    @property
    def principal(self) -> str:
        return f"{self.idp}:{self.login or self.subject}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Identity:
        # Rows written by older versions carry fields that no longer exist.
        known = {field.name for field in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})


class Allowlist:
    """`VAULT_ALLOWED_PRINCIPALS`, e.g. `github:octocat,github:hubot`."""

    def __init__(self, logins: set[str]) -> None:
        self._logins = logins

    @classmethod
    def parse(cls, value: str) -> Allowlist:
        logins: set[str] = set()
        for item in (part.strip() for part in value.split(",")):
            if not item:
                continue
            kind, _, name = item.partition(":")
            if kind.lower() != _KIND or not name.strip():
                raise ValueError(
                    f"VAULT_ALLOWED_PRINCIPALS: '{item}' is not github:<login>"
                )
            logins.add(name.strip().lower())
        return cls(logins)

    def __bool__(self) -> bool:
        return bool(self._logins)

    def matches(self, identity: Identity) -> bool:
        return identity.idp == _KIND and identity.login.lower() in self._logins


class AccessPolicy:
    """The allowlist, or without one the first account that ever logged in."""

    def __init__(self, allowlist: Allowlist, database: Database) -> None:
        self._allowlist = allowlist
        self._database = database

    def admit(self, identity: Identity) -> bool:
        """Decide a login; the first one admitted becomes the owner.

        The owner is recorded with an allowlist too, so that losing the list
        (an unset variable) does not let the next account claim the secrets.
        """
        if self._allowlist:
            if not self._allowlist.matches(identity):
                return False
            self._claim(identity)
            return True
        return self._claim(identity) == identity.key

    def _claim(self, identity: Identity) -> str:
        """Record the owner if there is none yet; returns the owner's key."""
        with self._database.session() as session:
            owner = session.get(MetaRow, _OWNER)
            if owner is None:
                session.add(MetaRow(key=_OWNER, value=identity.key))
                logger.info("First login, vault owner is now %s", identity.principal)
                return identity.key
            return owner.value

    def is_allowed(self, identity: Identity) -> bool:
        """Whether an earlier login is still valid."""
        if self._allowlist:
            return self._allowlist.matches(identity)
        return self._database.get_meta(_OWNER) == identity.key
