"""Keeps the passphrase on the key volume; the user never sees or types it.

The new passphrase is first written next to the current one, then the data key
is re-wrapped, then the file is renamed. A crash between any two steps leaves a
file that still unlocks the store.
"""

import logging
import secrets
from pathlib import Path
from typing import Protocol

from appkit_vault.crypto.envelope import (
    DataCipher,
    DecryptionError,
    WrappedKey,
    generate_data_key,
    unwrap_key,
    wrap_key,
)
from appkit_vault.files import ensure_dir, file_lock, fsync_dir, write_atomic

logger = logging.getLogger(__name__)

PASSPHRASE_FILE = "passphrase"  # noqa: S105
PENDING_FILE = "passphrase.new"


class KeyringError(Exception):
    """The store cannot be unlocked."""


class WrappedKeyStore(Protocol):
    def load_wrapped_key(self) -> WrappedKey | None: ...

    def save_wrapped_key(self, wrapped: WrappedKey) -> None: ...


class Keyring:
    def __init__(self, keys_dir: Path, store: WrappedKeyStore) -> None:
        self._dir = keys_dir
        self._store = store
        self._current = keys_dir / PASSPHRASE_FILE
        self._pending = keys_dir / PENDING_FILE

    def open(self, initial_passphrase: str | None) -> DataCipher:
        """Unlock the store, creating it on the first start."""
        ensure_dir(self._dir)
        with file_lock(self._dir / ".lock"):
            wrapped = self._store.load_wrapped_key()
            if wrapped is None:
                return DataCipher(self._create(initial_passphrase))
            return DataCipher(self._unlock(wrapped, initial_passphrase))

    def rotate(self) -> None:
        """Re-wrap the data key with a new passphrase; values stay as they are."""
        ensure_dir(self._dir)
        with file_lock(self._dir / ".lock"):
            wrapped = self._store.load_wrapped_key()
            if wrapped is None:
                raise KeyringError("There is no secret store to rotate yet.")
            self._replace_passphrase(self._unlock(wrapped, None))
            logger.info("Passphrase of the secret store rotated")

    def _create(self, initial_passphrase: str | None) -> bytes:
        data_key = generate_data_key()
        if initial_passphrase:
            self._store.save_wrapped_key(wrap_key(data_key, initial_passphrase))
        self._replace_passphrase(data_key)
        logger.info("Secret store created")
        return data_key

    def _unlock(self, wrapped: WrappedKey, initial_passphrase: str | None) -> bytes:
        data_key = self._try_file(wrapped, self._current)
        if data_key is not None:
            self._pending.unlink(missing_ok=True)
            return data_key
        data_key = self._try_file(wrapped, self._pending)
        if data_key is not None:
            self._promote()
            return data_key
        if initial_passphrase:
            try:
                data_key = unwrap_key(wrapped, initial_passphrase)
            except DecryptionError:
                pass
            else:
                self._replace_passphrase(data_key)
                return data_key
        raise KeyringError(
            "cannot unlock the secret store: the key volume does not belong to "
            "this data volume. Restore it, or delete the data volume to start over."
        )

    @staticmethod
    def _try_file(wrapped: WrappedKey, path: Path) -> bytes | None:
        if not path.is_file():
            return None
        try:
            return unwrap_key(wrapped, path.read_text().strip())
        except DecryptionError:
            return None

    def _replace_passphrase(self, data_key: bytes) -> None:
        passphrase = secrets.token_urlsafe(48)
        write_atomic(self._pending, passphrase.encode())
        self._store.save_wrapped_key(wrap_key(data_key, passphrase))
        self._promote()

    def _promote(self) -> None:
        self._pending.replace(self._current)
        fsync_dir(self._dir)
