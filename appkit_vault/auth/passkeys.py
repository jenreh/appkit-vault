"""Passkeys (WebAuthn): a way to sign in again without asking GitHub.

A passkey is added by someone who is signed in, and stands for that identity.
"""

import hashlib
import ipaddress
import logging
import secrets
import threading
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from fido2.server import Fido2Server, reject_cross_origin
from fido2.webauthn import (
    AttestedCredentialData,
    AuthenticationResponse,
    PublicKeyCredentialRpEntity,
    PublicKeyCredentialUserEntity,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)
from sqlalchemy import delete, select

from appkit_vault.auth.flows import TooManyLoginsError
from appkit_vault.auth.identity import AccessPolicy, Identity
from appkit_vault.auth.providers import DeniedError, LoginError
from appkit_vault.storage.database import Database
from appkit_vault.storage.models import PasskeyRow

logger = logging.getLogger(__name__)

CHALLENGE_LIFETIME = 300
MAX_CHALLENGES = 100
MAX_NAME = 64
_DEFAULT_NAME = "Passkey"
_VERIFIED = UserVerificationRequirement.REQUIRED


class PasskeyError(LoginError):
    error = "invalid_request"


@dataclass(frozen=True)
class Site:
    """The page a passkey is used on; browsers tie passkeys to the host name."""

    host: str
    origin: str

    @classmethod
    def from_host_header(cls, header: str) -> Site:
        origin = f"https://{header.lower()}"
        return cls(urlsplit(origin).hostname or "", origin)

    @property
    def has_passkeys(self) -> bool:
        """WebAuthn works with host names only, not with IP addresses."""
        try:
            ipaddress.ip_address(self.host)
        except ValueError:
            return True
        return False


@dataclass(frozen=True)
class Challenge:
    """`id` goes into a cookie, `options` to the browser's WebAuthn call."""

    id: str
    options: dict[str, Any]


@dataclass(frozen=True)
class Passkey:
    id: str
    name: str
    host: str
    created: int
    last_used: int | None


@dataclass(frozen=True)
class _Pending:
    site: Site
    account: str | None
    """Who adds a passkey; None for a sign-in."""
    state: Any
    expires: float


class _Challenges:
    """Challenges waiting for their answer, in memory; each works once."""

    def __init__(self, clock: Callable[[], float]) -> None:
        self._clock = clock
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()

    def add(self, site: Site, account: str | None, state: Any) -> str:
        now = self._clock()
        challenge_id = secrets.token_urlsafe(32)
        with self._lock:
            self._pending = {
                key: item for key, item in self._pending.items() if item.expires > now
            }
            if len(self._pending) >= MAX_CHALLENGES:
                raise TooManyLoginsError(
                    "Too many logins in progress; try again in a few minutes."
                )
            self._pending[challenge_id] = _Pending(
                site, account, state, now + CHALLENGE_LIFETIME
            )
        return challenge_id

    def take(self, challenge_id: str, account: str | None) -> _Pending:
        with self._lock:
            pending = self._pending.pop(challenge_id, None)
        if (
            pending is None
            or pending.expires <= self._clock()
            or pending.account != account
        ):
            raise PasskeyError("The request has expired; try again.")
        return pending


def _server(site: Site) -> Fido2Server:
    if not site.has_passkeys:
        raise PasskeyError("Passkeys need a host name, not an IP address.")
    return Fido2Server(
        PublicKeyCredentialRpEntity(id=site.host, name="appkit vault"),
        # The default would also accept other ports and subdomains.
        verify_origin=lambda origin: origin == site.origin,
        verify_top_origin=reject_cross_origin,
    )


@contextmanager
def _refusing_invalid() -> Generator[None]:
    """fido2 raises plain built-in errors for malformed and wrong answers."""
    try:
        yield
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        logger.warning("Refused a passkey: %r", exc)
        raise PasskeyError("The passkey was not accepted.") from exc


def _row_id(credential_id: bytes) -> str:
    return hashlib.sha256(credential_id).hexdigest()


def _clean_name(name: object) -> str:
    text = name.strip() if isinstance(name, str) else ""
    return text[:MAX_NAME] or _DEFAULT_NAME


class Passkeys:
    def __init__(
        self, database: Database, access: AccessPolicy, clock: Callable[[], float]
    ) -> None:
        self._database = database
        self._access = access
        self._clock = clock
        self._challenges = _Challenges(clock)

    def available(self, site: Site) -> bool:
        """Whether anyone can sign in with a passkey on this site."""
        query = select(PasskeyRow.id).where(PasskeyRow.host == site.host).limit(1)
        with self._database.session() as session:
            return session.scalar(query) is not None

    def of(self, identity: Identity) -> list[Passkey]:
        return [
            Passkey(row.id, row.name, row.host, row.created, row.last_used)
            for row in self._rows(identity)
        ]

    def remove(self, identity: Identity, passkey_id: str) -> None:
        with self._database.session() as session:
            session.execute(
                delete(PasskeyRow).where(
                    PasskeyRow.id == passkey_id, PasskeyRow.account == identity.key
                )
            )

    def start_adding(self, identity: Identity, site: Site) -> Challenge:
        options, state = _server(site).register_begin(
            PublicKeyCredentialUserEntity(
                # Stable and without personal data, as WebAuthn asks for.
                id=hashlib.sha256(identity.key.encode()).digest(),
                name=identity.principal,
                display_name=identity.principal,
            ),
            credentials=[
                AttestedCredentialData(row.credential)
                for row in self._rows(identity)
                if row.host == site.host
            ],
            resident_key_requirement=ResidentKeyRequirement.REQUIRED,
            user_verification=_VERIFIED,
        )
        challenge_id = self._challenges.add(site, identity.key, state)
        return Challenge(challenge_id, dict(options)["publicKey"])

    def finish_adding(
        self, challenge_id: str, identity: Identity, name: object, answer: Any
    ) -> None:
        pending = self._challenges.take(challenge_id, identity.key)
        with _refusing_invalid():
            data = _server(pending.site).register_complete(pending.state, answer)
        credential = data.credential_data
        if credential is None:
            raise PasskeyError("The passkey was not accepted.")
        row = PasskeyRow(
            id=_row_id(credential.credential_id),
            account=identity.key,
            identity=identity.to_dict(),
            host=pending.site.host,
            name=_clean_name(name),
            credential=bytes(credential),
            counter=data.counter,
            created=int(self._clock()),
        )
        with self._database.session() as session:
            if session.get(PasskeyRow, row.id) is not None:
                raise PasskeyError("This passkey was added before.")
            session.add(row)
        logger.info("Passkey added for %s", identity.principal)

    def start_login(self, site: Site) -> Challenge:
        options, state = _server(site).authenticate_begin(user_verification=_VERIFIED)
        challenge_id = self._challenges.add(site, None, state)
        return Challenge(challenge_id, dict(options)["publicKey"])

    def finish_login(self, challenge_id: str, answer: Any) -> Identity:
        """Whose passkey answered the challenge, if they may still sign in."""
        pending = self._challenges.take(challenge_id, None)
        with _refusing_invalid(), self._database.session() as session:
            response = AuthenticationResponse.from_dict(answer)
            row = session.get(PasskeyRow, _row_id(response.raw_id))
            if row is None or row.host != pending.site.host:
                raise ValueError("Unknown passkey")
            _server(pending.site).authenticate_complete(
                pending.state, [AttestedCredentialData(row.credential)], response
            )
            self._count_use(row, response.response.authenticator_data.counter)
            identity = Identity.from_dict(row.identity)
        if not self._access.is_allowed(identity):
            raise DeniedError(f"{identity.principal} is not allowed to use this vault.")
        logger.info("Passkey login of %s", identity.principal)
        return identity

    def _count_use(self, row: PasskeyRow, counter: int) -> None:
        """A counter that stands still means a copy; synced passkeys send 0."""
        if (counter or row.counter) and counter <= row.counter:
            raise ValueError("Signature counter did not grow")
        row.counter = counter
        row.last_used = int(self._clock())

    def _rows(self, identity: Identity) -> list[PasskeyRow]:
        query = (
            select(PasskeyRow)
            .where(PasskeyRow.account == identity.key)
            .order_by(PasskeyRow.created, PasskeyRow.id)
        )
        with self._database.session() as session:
            return list(session.scalars(query))
