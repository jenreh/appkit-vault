"""Tables of the vault. Unix times need 64 bits on PostgreSQL."""

from sqlalchemy import JSON, BigInteger, ForeignKey, LargeBinary, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class MetaRow(Base):
    __tablename__ = "vault_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class SecretRow(Base):
    __tablename__ = "secrets"

    name_key: Mapped[str] = mapped_column(String(127), primary_key=True)
    name: Mapped[str] = mapped_column(String(127))
    deleted_at: Mapped[int | None] = mapped_column(BigInteger)


class VersionRow(Base):
    __tablename__ = "secret_versions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    version: Mapped[str] = mapped_column(String(32), unique=True)
    name_key: Mapped[str] = mapped_column(
        ForeignKey("secrets.name_key", ondelete="CASCADE"), index=True
    )
    nonce: Mapped[bytes] = mapped_column(LargeBinary)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    content_type: Mapped[str | None] = mapped_column(String(255))
    enabled: Mapped[bool]
    nbf: Mapped[int | None] = mapped_column(BigInteger)
    exp: Mapped[int | None] = mapped_column(BigInteger)
    tags: Mapped[dict[str, str] | None] = mapped_column(JSON)
    created: Mapped[int] = mapped_column(BigInteger)
    updated: Mapped[int] = mapped_column(BigInteger)


class LoginRow(Base):
    """One `login`; revoking it ends its access and refresh tokens."""

    __tablename__ = "logins"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity: Mapped[dict] = mapped_column(JSON)
    created: Mapped[int] = mapped_column(BigInteger)
    revoked: Mapped[bool] = mapped_column(default=False)


class RefreshTokenRow(Base):
    __tablename__ = "refresh_tokens"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    login_id: Mapped[str] = mapped_column(
        ForeignKey("logins.id", ondelete="CASCADE"), index=True
    )
    expires: Mapped[int] = mapped_column(BigInteger)
    used: Mapped[bool] = mapped_column(default=False)


class UiSessionRow(Base):
    __tablename__ = "ui_sessions"

    id_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity: Mapped[dict] = mapped_column(JSON)
    csrf: Mapped[str] = mapped_column(String(64))
    last_seen: Mapped[int] = mapped_column(BigInteger)


class PasskeyRow(Base):
    """The public half of a passkey; the private key never leaves the device."""

    __tablename__ = "passkeys"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    """Hash of the credential id, which can be up to 1023 bytes long."""
    account: Mapped[str] = mapped_column(String(255), index=True)
    identity: Mapped[dict] = mapped_column(JSON)
    host: Mapped[str] = mapped_column(String(253))
    name: Mapped[str] = mapped_column(String(64))
    credential: Mapped[bytes] = mapped_column(LargeBinary)
    counter: Mapped[int] = mapped_column(BigInteger)
    created: Mapped[int] = mapped_column(BigInteger)
    last_used: Mapped[int | None] = mapped_column(BigInteger)
