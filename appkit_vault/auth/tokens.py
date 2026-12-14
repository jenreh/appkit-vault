"""The vault's own tokens: JWT access tokens and rotating refresh tokens."""

import hashlib
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass

import jwt
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from appkit_vault.auth.identity import AccessPolicy, Identity
from appkit_vault.storage.database import Database
from appkit_vault.storage.models import LoginRow, RefreshTokenRow

logger = logging.getLogger(__name__)

AUDIENCE = "https://vault.azure.net"
ISSUER = "appkit-vault"
ACCESS_LIFETIME = 3600
REFRESH_LIFETIME = 30 * 86400
_ALGORITHM = "HS256"


class InvalidTokenError(Exception):
    """A refused token; `description` is safe to hand back to the client."""

    def __init__(self, description: str) -> None:
        super().__init__(description)
        self.description = description


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    refresh_token: str
    principal: str
    expires_in: int = ACCESS_LIFETIME


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class TokenService:
    def __init__(
        self,
        database: Database,
        signing_key: bytes,
        access: AccessPolicy,
        clock: Callable[[], float],
    ) -> None:
        self._database = database
        self._key = signing_key
        self._access = access
        self._clock = clock

    def issue(self, identity: Identity) -> TokenPair:
        login_id = secrets.token_hex(16)
        with self._database.session() as session:
            self._drop_expired(session)
            session.add(
                LoginRow(
                    id=login_id,
                    identity=identity.to_dict(),
                    created=int(self._clock()),
                )
            )
            session.flush()
            refresh = self._add_refresh_token(session, login_id)
        logger.info("Login of %s", identity.principal)
        return self._pair(identity, login_id, refresh)

    def refresh(self, token: str) -> TokenPair:
        """Exchange a refresh token; it cannot be used a second time."""
        with self._database.session() as session:
            row = session.get(RefreshTokenRow, digest(token))
            login = session.get(LoginRow, row.login_id) if row else None
            if row is None or login is None or login.revoked:
                raise InvalidTokenError("The login is not valid.")
            reused = row.used
            if reused:
                # A copy of the token is in use somewhere: end this login.
                login.revoked = True
            elif row.expires <= self._clock():
                raise InvalidTokenError("The login has expired.")
            else:
                row.used = True
                refresh = self._add_refresh_token(session, login.id)
            identity = Identity.from_dict(login.identity)
            login_id = login.id
        if reused:
            logger.warning(
                "Refresh token reused, login of %s ended", identity.principal
            )
            raise InvalidTokenError("The login is not valid.")
        if not self._access.is_allowed(identity):
            raise InvalidTokenError("The account is no longer allowed.")
        return self._pair(identity, login_id, refresh)

    def revoke(self, token: str) -> None:
        with self._database.session() as session:
            row = session.get(RefreshTokenRow, digest(token))
            login = session.get(LoginRow, row.login_id) if row else None
            if login is not None:
                login.revoked = True

    def verify(self, access_token: str) -> Identity:
        try:
            claims = jwt.decode(
                access_token,
                self._key,
                algorithms=[_ALGORITHM],
                audience=AUDIENCE,
                issuer=ISSUER,
                options={
                    "require": ["exp", "sub", "sid", "aud", "iss"],
                    # Checked below against the injected clock.
                    "verify_exp": False,
                    "verify_iat": False,
                },
            )
        except jwt.PyJWTError as exc:
            raise InvalidTokenError("The access token is not valid.") from exc
        if claims["exp"] <= self._clock():
            raise InvalidTokenError("The access token has expired.")
        with self._database.session() as session:
            login = session.get(LoginRow, claims["sid"])
            if login is None or login.revoked:
                raise InvalidTokenError("The login was ended.")
            identity = Identity.from_dict(login.identity)
        if not self._access.is_allowed(identity):
            raise InvalidTokenError("The account is no longer allowed.")
        return identity

    def _pair(self, identity: Identity, login_id: str, refresh: str) -> TokenPair:
        now = int(self._clock())
        claims = {
            "iss": ISSUER,
            "aud": AUDIENCE,
            "sub": identity.key,
            "name": identity.principal,
            "sid": login_id,
            "iat": now,
            "exp": now + ACCESS_LIFETIME,
        }
        access = jwt.encode(claims, self._key, algorithm=_ALGORITHM)
        return TokenPair(access, refresh, identity.principal)

    def _add_refresh_token(self, session: Session, login_id: str) -> str:
        token = secrets.token_urlsafe(48)
        session.add(
            RefreshTokenRow(
                token_hash=digest(token),
                login_id=login_id,
                expires=int(self._clock()) + REFRESH_LIFETIME,
            )
        )
        return token

    def _drop_expired(self, session: Session) -> None:
        """Forget logins whose every refresh token has expired."""
        now = int(self._clock())
        alive = select(RefreshTokenRow.login_id).where(RefreshTokenRow.expires > now)
        session.execute(delete(LoginRow).where(LoginRow.id.not_in(alive)))
