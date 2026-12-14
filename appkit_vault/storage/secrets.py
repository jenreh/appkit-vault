"""Secrets, their versions and soft delete; used by the REST API and the UI."""

import logging
import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum, auto
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from appkit_vault.crypto.envelope import DataCipher, Sealed
from appkit_vault.storage.database import Database
from appkit_vault.storage.models import SecretRow, VersionRow

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"[0-9a-zA-Z-]{1,127}")
MAX_VALUE_BYTES = 25 * 1024
MAX_CONTENT_TYPE = 255
MAX_TAGS = 15
MAX_TAG_LENGTH = 512
MAX_TIMESTAMP = 253_402_300_799  # 9999-12-31, the last date Python can format


class SecretError(Exception):
    pass


class NotFoundError(SecretError):
    pass


class DeletedConflictError(SecretError):
    """The name belongs to a deleted secret that was not purged."""


class DisabledError(SecretError):
    pass


class InvalidSecretError(SecretError):
    pass


class AlreadyExistsError(SecretError):
    """`create` was asked for a name that is taken; `set` adds a version."""


class _Unset(Enum):
    UNSET = auto()


UNSET = _Unset.UNSET
type Unset = Literal[_Unset.UNSET]
SortKey = Literal["name", "updated"]


@dataclass(frozen=True)
class SecretProperties:
    content_type: str | None = None
    enabled: bool = True
    nbf: int | None = None
    exp: int | None = None
    tags: dict[str, str] | None = None


@dataclass(frozen=True)
class PropertyChanges:
    """New values for some properties; `UNSET` keeps a property as it is."""

    content_type: str | Unset | None = UNSET
    enabled: bool | Unset = UNSET
    nbf: int | Unset | None = UNSET
    exp: int | Unset | None = UNSET
    tags: dict[str, str] | Unset | None = UNSET

    @classmethod
    def replacing(cls, properties: SecretProperties) -> PropertyChanges:
        """Changes that set every property to the one in `properties`."""
        return cls(**vars(properties))

    def apply(self, properties: SecretProperties) -> SecretProperties:
        given = {key: value for key, value in vars(self).items() if value is not UNSET}
        return replace(properties, **given)


@dataclass(frozen=True)
class SecretRecord:
    name: str
    version: str
    properties: SecretProperties
    created: int
    updated: int
    value: str | None = None
    deleted_at: int | None = None


def validate_name(name: str) -> str:
    if not NAME_PATTERN.fullmatch(name):
        raise InvalidSecretError(
            "Secret names may only contain letters, digits and '-' "
            "(1 to 127 characters)."
        )
    return name


def validate_properties(properties: SecretProperties) -> None:
    content_type = properties.content_type
    if content_type is not None and len(content_type) > MAX_CONTENT_TYPE:
        raise InvalidSecretError("The content type is too long.")
    for stamp in (properties.nbf, properties.exp):
        if stamp is not None and not 0 <= stamp <= MAX_TIMESTAMP:
            raise InvalidSecretError("Dates must be between 1970 and 9999.")
    tags = properties.tags or {}
    if len(tags) > MAX_TAGS:
        raise InvalidSecretError(f"At most {MAX_TAGS} tags are allowed.")
    if any(len(item) > MAX_TAG_LENGTH for pair in tags.items() for item in pair):
        raise InvalidSecretError("Tag names and values are limited to 512 characters.")


def _aad(name_key: str, version: str) -> bytes:
    return f"{name_key}\x00{version}".encode()


def _record(
    secret: SecretRow, row: VersionRow, value: str | None = None
) -> SecretRecord:
    return SecretRecord(
        name=secret.name,
        version=row.version,
        properties=SecretProperties(
            row.content_type, row.enabled, row.nbf, row.exp, row.tags
        ),
        created=row.created,
        updated=row.updated,
        value=value,
        deleted_at=secret.deleted_at,
    )


_SORT_KEYS: dict[SortKey, Callable[[SecretRecord], Any]] = {
    "name": lambda record: record.name.lower(),
    "updated": lambda record: record.updated,
}


def _secret(session: Session, name: str, *, deleted: bool = False) -> SecretRow:
    row = session.get(SecretRow, validate_name(name).lower())
    if row is None or (row.deleted_at is not None) != deleted:
        kind = "Deleted secret" if deleted else "Secret"
        raise NotFoundError(f"{kind} not found: {name}")
    return row


def _versions(session: Session, name_key: str) -> list[VersionRow]:
    query = select(VersionRow).where(VersionRow.name_key == name_key)
    return list(session.scalars(query.order_by(VersionRow.id)))


def _version(session: Session, secret: SecretRow, version: str | None) -> VersionRow:
    rows = _versions(session, secret.name_key)
    if not version:
        return rows[-1]
    for row in rows:
        if row.version == version.lower():
            return row
    raise NotFoundError(f"Secret version not found: {secret.name}/{version}")


def secret_names(database: Database) -> list[str]:
    """Names of the live secrets; needs no data key, so nothing is unlocked."""
    query = (
        select(SecretRow.name)
        .where(SecretRow.deleted_at.is_(None))
        .order_by(SecretRow.name_key)
    )
    with database.session() as session:
        return list(session.scalars(query))


class SecretService:
    def __init__(
        self,
        database: Database,
        cipher: DataCipher,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._database = database
        self._cipher = cipher
        self._clock = clock

    def create(
        self, name: str, value: str, properties: SecretProperties | None = None
    ) -> SecretRecord:
        """A new secret; for a name that exists, `set` adds a version."""
        return self._store(name, value, properties, new=True)

    def set(
        self, name: str, value: str, properties: SecretProperties | None = None
    ) -> SecretRecord:
        """A new version, and the secret itself if it does not exist yet."""
        return self._store(name, value, properties, new=False)

    def _store(
        self,
        name: str,
        value: str,
        properties: SecretProperties | None,
        *,
        new: bool,
    ) -> SecretRecord:
        validate_name(name)
        properties = properties or SecretProperties()
        validate_properties(properties)
        if len(value.encode()) > MAX_VALUE_BYTES:
            raise InvalidSecretError("The value is larger than 25 KB.")
        name_key = name.lower()
        version = uuid.uuid4().hex
        sealed = self._cipher.encrypt(value, _aad(name_key, version))
        now = int(self._clock())
        with self._database.session() as session:
            secret = session.get(SecretRow, name_key)
            if secret is None:
                secret = SecretRow(name_key=name_key, name=name)
                session.add(secret)
                session.flush()
            elif secret.deleted_at is not None:
                raise DeletedConflictError(
                    f"Secret {name} is deleted but recoverable; recover or purge it."
                )
            elif new:
                raise AlreadyExistsError(
                    "A secret with this name exists; add a new version instead."
                )
            row = VersionRow(
                version=version,
                name_key=name_key,
                nonce=sealed.nonce,
                ciphertext=sealed.ciphertext,
                created=now,
                updated=now,
                **vars(properties),
            )
            session.add(row)
            session.flush()
            logger.debug("Stored a new secret version")
            return _record(secret, row, value)

    def get(self, name: str, version: str | None = None) -> SecretRecord:
        with self._database.session() as session:
            secret = _secret(session, name)
            row = _version(session, secret, version)
            if not row.enabled:
                raise DisabledError(
                    "Operation get is not allowed on a disabled secret."
                )
            value = self._cipher.decrypt(
                Sealed(row.nonce, row.ciphertext), _aad(secret.name_key, row.version)
            )
            return _record(secret, row, value)

    def properties(self, name: str, version: str | None = None) -> SecretRecord:
        with self._database.session() as session:
            secret = _secret(session, name)
            return _record(secret, _version(session, secret, version))

    def update(
        self, name: str, version: str | None, changes: PropertyChanges
    ) -> SecretRecord:
        """Apply `changes` to the properties of a version; the value stays."""
        with self._database.session() as session:
            secret = _secret(session, name)
            row = _version(session, secret, version)
            merged = changes.apply(_record(secret, row).properties)
            validate_properties(merged)
            for field, value in vars(merged).items():
                setattr(row, field, value)
            row.updated = int(self._clock())
            return _record(secret, row)

    def list_secrets(self) -> list[SecretRecord]:
        """The latest version of every secret, without values, by name."""
        return self._latest(deleted=False)

    def search(
        self, text: str = "", *, sort: SortKey = "name", descending: bool = False
    ) -> list[SecretRecord]:
        """Secrets whose name contains `text`, in the order asked for."""
        needle = text.lower()
        found = [r for r in self.list_secrets() if needle in r.name.lower()]
        return sorted(found, key=_SORT_KEYS[sort], reverse=descending)

    def list_deleted(self) -> list[SecretRecord]:
        return self._latest(deleted=True)

    def _latest(self, *, deleted: bool) -> list[SecretRecord]:
        condition = (
            SecretRow.deleted_at.is_not(None)
            if deleted
            else SecretRow.deleted_at.is_(None)
        )
        query = (
            select(SecretRow, VersionRow)
            .join(VersionRow, VersionRow.name_key == SecretRow.name_key)
            .where(condition)
            .order_by(SecretRow.name_key, VersionRow.id)
        )
        with self._database.session() as session:
            latest = {
                secret.name_key: _record(secret, row)
                for secret, row in session.execute(query)
            }
        return list(latest.values())

    def list_versions(self, name: str) -> list[SecretRecord]:
        with self._database.session() as session:
            secret = _secret(session, name)
            return [_record(secret, row) for row in _versions(session, secret.name_key)]

    def delete(self, name: str) -> SecretRecord:
        with self._database.session() as session:
            secret = _secret(session, name)
            secret.deleted_at = int(self._clock())
            logger.debug("Soft deleted a secret")
            return _record(secret, _version(session, secret, None))

    def get_deleted(self, name: str) -> SecretRecord:
        with self._database.session() as session:
            secret = _secret(session, name, deleted=True)
            return _record(secret, _version(session, secret, None))

    def recover(self, name: str) -> SecretRecord:
        with self._database.session() as session:
            secret = _secret(session, name, deleted=True)
            secret.deleted_at = None
            return _record(secret, _version(session, secret, None))

    def purge(self, name: str) -> None:
        with self._database.session() as session:
            session.delete(_secret(session, name, deleted=True))
            logger.debug("Purged a secret")
