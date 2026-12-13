"""Who logged in, and who may."""

from dataclasses import asdict, dataclass, fields
from typing import Any, Protocol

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


class ClaimStore(Protocol):
    """Values that are written once and then never change."""

    def get_meta(self, key: str) -> str | None: ...

    def claim_meta(self, key: str, value: str) -> str: ...


def _account_key(identity: Identity) -> str:
    return f"account:{identity.idp}:{identity.login.lower()}"


class AccessPolicy:
    """The allowlist, or without one the first account that ever logged in.

    Allowlisted names are pinned to the account that used them first: GitHub
    frees renamed and deleted names, and a new holder must not inherit access.
    """

    def __init__(self, allowlist: Allowlist, claims: ClaimStore) -> None:
        self._allowlist = allowlist
        self._claims = claims

    def admit(self, identity: Identity) -> bool:
        """Decide a login; the first one admitted becomes the owner.

        The owner is recorded with an allowlist too, so that losing the list
        (an unset variable) does not let the next account claim the secrets.
        """
        if not self._allowlist:
            return self._claim(_OWNER, identity)
        if not self._allowlist.matches(identity):
            return False
        self._claim(_OWNER, identity)
        return self._claim(_account_key(identity), identity)

    def is_allowed(self, identity: Identity) -> bool:
        """Whether an earlier login is still valid."""
        if not self._allowlist:
            return self._claims.get_meta(_OWNER) == identity.key
        pinned = self._claims.get_meta(_account_key(identity))
        return self._allowlist.matches(identity) and pinned == identity.key

    def _claim(self, key: str, identity: Identity) -> bool:
        return self._claims.claim_meta(key, identity.key) == identity.key
