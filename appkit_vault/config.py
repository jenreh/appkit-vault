"""Settings of the vault service, read from `VAULT_*` environment variables.

The optional file `ENV_FILE` holds the same variables, so a launchd agent needs no
shell profile. The real environment wins over it.
"""

import sys
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from appkit_vault.crypto.passphrases import KEYCHAIN_PLATFORMS

CONFIG_HOME = Path.home() / ".config"
SERVER_HOME = CONFIG_HOME / "appkit-vault"
"""Settings, data, keys and logs of the vault server."""
# Shared with appkit clients and devcontainers, which read `ca.pem` from here.
CERTS_DIR = CONFIG_HOME / "appkit" / "vault-certs"
LOG_DIR = SERVER_HOME / "logs"
PID_FILE = SERVER_HOME / "vault.pid"
ENV_FILE = SERVER_HOME / "vault.env"


class VaultSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="VAULT_",
        env_file=ENV_FILE,
        env_ignore_empty=True,
        extra="ignore",
        # Validation errors would repeat passphrases and database passwords.
        hide_input_in_errors=True,
    )

    data_dir: Path = SERVER_HOME / "data"
    keys_dir: Path = SERVER_HOME / "keys"
    # Consumers (devcontainers, host tools) read `ca.pem` from here.
    certs_dir: Path = CERTS_DIR

    github_client_id: str | None = None
    allowed_principals: str = ""
    allowed_hosts: str = ""
    # Apple Container redirects this address to 127.0.0.1 (--container-dns). It is
    # from TEST-NET-3 (RFC 5737), which no real network uses.
    container_dns_ip: IPv4Address = IPv4Address("203.0.113.113")
    initial_passphrase: SecretStr | None = None
    # PostgreSQL instead of the SQLite file below `data_dir`.
    database_url: SecretStr | None = None
    # A passphrase from the operator, instead of a generated one.
    passphrase: SecretStr | None = None
    passphrase_file: Path | None = None
    # Where the generated passphrase lives; files are for Linux and containers.
    passphrase_store: Literal["keychain", "file"] = Field(
        default_factory=lambda: (
            "keychain" if sys.platform in KEYCHAIN_PLATFORMS else "file"
        )
    )

    @field_validator("github_client_id", "initial_passphrase", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: Any) -> Any:
        return None if value == "" else value

    @model_validator(mode="after")
    def _one_passphrase(self) -> Self:
        if self.passphrase and self.passphrase_file:
            raise ValueError(
                "Set only one of VAULT_PASSPHRASE and VAULT_PASSPHRASE_FILE."
            )
        return self

    @field_validator("passphrase_store")
    @classmethod
    def _keychain_needs_one(cls, value: str) -> str:
        if value == "keychain" and sys.platform not in KEYCHAIN_PLATFORMS:
            raise ValueError("The keychain passphrase store needs macOS or Windows.")
        return value

    @field_validator("data_dir", "keys_dir", "certs_dir")
    @classmethod
    def _expand_home(cls, value: Path) -> Path:
        return value.expanduser()

    @property
    def database_path(self) -> Path:
        return self.data_dir / "vault.db"

    @property
    def database_source(self) -> Path | str:
        """The URL of the PostgreSQL database, or the path of the SQLite file."""
        if self.database_url:
            return self.database_url.get_secret_value()
        return self.database_path

    @property
    def has_given_passphrase(self) -> bool:
        return bool(self.passphrase or self.passphrase_file)

    @property
    def extra_hosts(self) -> list[str]:
        return [h.strip().lower() for h in self.allowed_hosts.split(",") if h.strip()]
