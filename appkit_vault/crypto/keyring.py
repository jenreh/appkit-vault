"""Unlocks the data key with a generated passphrase the user never sees.

The passphrase lives in a `PassphraseStore`: the macOS login keychain, or files
in the key folder. Passphrases found in a `legacy` store are moved to the main
store on the next start.
"""

import logging
import secrets
from collections.abc import Generator, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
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
from appkit_vault.crypto.passphrases import (
    FilePassphrases,
    PassphraseError,
    PassphraseStore,
)
from appkit_vault.files import ensure_dir

logger = logging.getLogger(__name__)


class KeyringError(Exception):
    """The store cannot be unlocked."""


class WrappedKeyStore(Protocol):
    def load_wrapped_key(self) -> WrappedKey | None: ...

    def save_wrapped_key(self, wrapped: WrappedKey) -> None: ...

    def key_lock(self, keys_dir: Path) -> AbstractContextManager[None]: ...


def _unwrap(wrapped: WrappedKey, passphrase: str | None) -> bytes | None:
    if not passphrase:
        return None
    try:
        return unwrap_key(wrapped, passphrase)
    except DecryptionError:
        return None


class Keyring:
    def __init__(
        self,
        keys_dir: Path,
        store: WrappedKeyStore,
        passphrases: PassphraseStore | None = None,
        *,
        legacy: Sequence[PassphraseStore] = (),
    ) -> None:
        self._dir = keys_dir
        self._store = store
        self._passphrases = passphrases or FilePassphrases(keys_dir)
        self._legacy = legacy

    def open(self, initial_passphrase: str | None) -> DataCipher:
        """Unlock the store, creating it on the first start."""
        with self._locked():
            wrapped = self._store.load_wrapped_key()
            if wrapped is None:
                return DataCipher(self._create(initial_passphrase))
            return DataCipher(self._unlock(wrapped, initial_passphrase))

    def rotate(self) -> None:
        """Re-wrap the data key with a new passphrase; values stay as they are."""
        with self._locked():
            wrapped = self._store.load_wrapped_key()
            if wrapped is None:
                raise KeyringError("There is no secret store to rotate yet.")
            self._replace_passphrase(self._unlock(wrapped, None))
            logger.info("Passphrase of the secret store rotated")

    @contextmanager
    def _locked(self) -> Generator[None]:
        """One change at a time; a failing passphrase store is a `KeyringError`."""
        with self._store.key_lock(ensure_dir(self._dir)):
            try:
                yield
            except PassphraseError as exc:
                raise KeyringError(str(exc)) from exc

    def _create(self, initial_passphrase: str | None) -> bytes:
        data_key = generate_data_key()
        if initial_passphrase:
            self._store.save_wrapped_key(wrap_key(data_key, initial_passphrase))
        self._replace_passphrase(data_key)
        logger.info("Secret store created")
        return data_key

    def _unlock(self, wrapped: WrappedKey, initial_passphrase: str | None) -> bytes:
        main = self._passphrases
        if (data_key := _unwrap(wrapped, main.current())) is not None:
            main.discard_pending()
            return data_key
        if (data_key := _unwrap(wrapped, main.pending())) is not None:
            main.promote()
            return data_key
        for passphrase in (*self._legacy_passphrases(), initial_passphrase):
            if (data_key := _unwrap(wrapped, passphrase)) is not None:
                self._replace_passphrase(data_key)
                self._clear_legacy()
                return data_key
        raise KeyringError(
            "cannot unlock the secret store: its passphrase is missing. Restore "
            "the key folder (or keychain item), or delete the data to start over."
        )

    def _legacy_passphrases(self) -> Iterator[str | None]:
        for store in self._legacy:
            yield store.current()
            yield store.pending()

    def _clear_legacy(self) -> None:
        for store in self._legacy:
            store.clear()
        if self._legacy:
            logger.info("Passphrase moved to its new store")

    def _replace_passphrase(self, data_key: bytes) -> None:
        passphrase = secrets.token_urlsafe(48)
        self._passphrases.stage(passphrase)
        self._store.save_wrapped_key(wrap_key(data_key, passphrase))
        self._passphrases.promote()


class GivenKeyring:
    """Unlocks the data key with a passphrase that the operator provides."""

    def __init__(self, keys_dir: Path, store: WrappedKeyStore, passphrase: str) -> None:
        self._dir = keys_dir
        self._store = store
        self._passphrase = passphrase

    def open(self) -> DataCipher:
        """Unlock the store, creating it on the first start."""
        with self._store.key_lock(self._dir):
            if self._store.load_wrapped_key() is None:
                self._save(generate_data_key(), self._passphrase)
                logger.info("Secret store created")
            return self.unlock()

    def unlock(self) -> DataCipher:
        """Unlock an existing store; only reads."""
        data_key = _unwrap(self._wrapped(), self._passphrase)
        if data_key is None:
            raise KeyringError(
                "cannot unlock the secret store: the given passphrase is wrong."
            )
        return DataCipher(data_key)

    def rotate(self, new_passphrase: str) -> None:
        """Re-wrap the data key. A second run with the same passphrase is fine."""
        with self._store.key_lock(self._dir):
            wrapped = self._wrapped()
            if _unwrap(wrapped, new_passphrase) is not None:
                return
            data_key = _unwrap(wrapped, self._passphrase)
            if data_key is None:
                raise KeyringError(
                    "cannot rotate: neither the current nor the new passphrase "
                    "unlocks the secret store."
                )
            self._save(data_key, new_passphrase)
            logger.info("Passphrase of the secret store rotated")

    def _wrapped(self) -> WrappedKey:
        wrapped = self._store.load_wrapped_key()
        if wrapped is None:
            raise KeyringError("There is no secret store yet.")
        return wrapped

    def _save(self, data_key: bytes, passphrase: str) -> None:
        self._store.save_wrapped_key(wrap_key(data_key, passphrase))
