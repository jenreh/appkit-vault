"""Where the generated passphrase lives: the system keychain or key files.

The system keychain is the macOS login keychain or the Windows Credential
Manager. A rotation first stages the new passphrase, then re-wraps the data key,
then promotes it. A crash between two steps leaves a passphrase that still
unlocks.
"""

import subprocess
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from appkit_vault.files import fsync_dir, write_atomic

SERVICE = "appkit-vault"
NOT_FOUND = 44

Runner = Callable[[Sequence[str], str | None], subprocess.CompletedProcess[str]]


class PassphraseError(Exception):
    """The passphrase could not be stored."""


class PassphraseStore(Protocol):
    def current(self) -> str | None: ...

    def pending(self) -> str | None: ...

    def stage(self, passphrase: str) -> None:
        """Keep `passphrase` next to the current one."""

    def promote(self) -> None:
        """The staged passphrase becomes the current one."""

    def discard_pending(self) -> None: ...

    def clear(self) -> None: ...


class FilePassphrases:
    """Read-only files in the key folder; for Linux and containers."""

    def __init__(self, keys_dir: Path) -> None:
        self._dir = keys_dir
        self._current = keys_dir / "passphrase"
        self._pending = keys_dir / "passphrase.new"

    def current(self) -> str | None:
        return _read(self._current)

    def pending(self) -> str | None:
        return _read(self._pending)

    def stage(self, passphrase: str) -> None:
        write_atomic(self._pending, passphrase.encode())

    def promote(self) -> None:
        self._pending.replace(self._current)
        fsync_dir(self._dir)

    def discard_pending(self) -> None:
        self._pending.unlink(missing_ok=True)

    def clear(self) -> None:
        self.discard_pending()
        self._current.unlink(missing_ok=True)


def _read(path: Path) -> str | None:
    return path.read_text().strip() if path.is_file() else None


def read_passphrase(path: Path, source: str) -> str:
    """The passphrase in the file that `source`, a setting or option, names."""
    try:
        passphrase = path.expanduser().read_text().strip()
    except (OSError, UnicodeDecodeError) as exc:
        raise PassphraseError(f"{source}: cannot read {path}.") from exc
    if not passphrase:
        raise PassphraseError(f"{source}: {path} is empty.")
    return passphrase


class _SlotPassphrases(ABC):
    """A `current` and a `pending` slot in a system keychain.

    Every write is read back, so a keychain that drops it is an error.
    """

    _UNWRITABLE: str

    def current(self) -> str | None:
        return self._read("current")

    def pending(self) -> str | None:
        return self._read("pending")

    def stage(self, passphrase: str) -> None:
        self._save("pending", passphrase)

    def promote(self) -> None:
        staged = self.pending()
        if staged is None:
            raise PassphraseError("There is no staged passphrase to promote.")
        self._save("current", staged)
        self.discard_pending()

    def discard_pending(self) -> None:
        self._delete("pending")

    def clear(self) -> None:
        self._delete("pending")
        self._delete("current")

    def _save(self, slot: str, passphrase: str) -> None:
        self._write(slot, passphrase)
        if self._read(slot) != passphrase:
            raise PassphraseError(self._UNWRITABLE)

    @abstractmethod
    def _read(self, slot: str) -> str | None: ...

    @abstractmethod
    def _write(self, slot: str, passphrase: str) -> None: ...

    @abstractmethod
    def _delete(self, slot: str) -> None:
        """Remove the slot; a missing slot is no error."""


def _security(
    command: Sequence[str], stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        list(command), input=stdin, capture_output=True, text=True, check=False
    )


class KeychainPassphrases(_SlotPassphrases):
    """Generic passwords in the login keychain, written through `security -i`.

    The passphrase goes to `security` on stdin, never on its command line, so
    other processes cannot read it from the process list. Backups of the vault
    folder no longer contain what unlocks the secrets.
    """

    _UNWRITABLE = "Cannot write the passphrase to the login keychain; is it unlocked?"

    def __init__(self, vault_id: str, *, run: Runner = _security) -> None:
        self._vault_id = vault_id
        self._run = run

    def _account(self, slot: str) -> str:
        return f"{self._vault_id}/{slot}"

    def _read(self, slot: str) -> str | None:
        result = self._run(
            [
                "security",
                "find-generic-password",
                "-s",
                SERVICE,
                "-a",
                self._account(slot),
                "-w",
            ],
            None,
        )
        if result.returncode == NOT_FOUND:
            return None
        if result.returncode != 0:
            raise PassphraseError(
                f"Cannot read the login keychain: {result.stderr.strip()}"
            )
        return result.stdout.strip()

    def _write(self, slot: str, passphrase: str) -> None:
        # Generated passphrases are url-safe, so they need no quoting here.
        command = (
            f"add-generic-password -U -s {SERVICE} -a {self._account(slot)} "
            f"-l '{SERVICE} passphrase' -w {passphrase}\n"
        )
        self._run(["security", "-i"], command)

    def _delete(self, slot: str) -> None:
        self._run(
            [
                "security",
                "delete-generic-password",
                "-s",
                SERVICE,
                "-a",
                self._account(slot),
            ],
            None,
        )


class CredentialStore(Protocol):
    """Generic credentials by service and user name, as `keyring` offers them."""

    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


def _credential_manager() -> CredentialStore:
    """The Credential Manager of the user, kept on this machine only."""
    # Installed on Windows only.
    from keyring.backends.Windows import WinVaultKeyring  # ty: ignore[import-not-found]

    store = WinVaultKeyring()
    store.persist = "local machine"
    return store


class CredentialManagerPassphrases(_SlotPassphrases):
    """Generic credentials in the Windows Credential Manager of the user.

    Each slot is a credential of its own, `appkit-vault/<vault id>/<slot>`.
    Backups of the vault folder no longer contain what unlocks the secrets.
    """

    _UNWRITABLE = "Cannot write the passphrase to the Windows Credential Manager."

    def __init__(self, vault_id: str, *, store: CredentialStore | None = None) -> None:
        self._vault_id = vault_id
        self._store = store or _credential_manager()

    def _target(self, slot: str) -> str:
        return f"{SERVICE}/{self._vault_id}/{slot}"

    def _read(self, slot: str) -> str | None:
        return self._store.get_password(self._target(slot), SERVICE)

    def _write(self, slot: str, passphrase: str) -> None:
        self._store.set_password(self._target(slot), SERVICE, passphrase)

    def _delete(self, slot: str) -> None:
        if self._read(slot) is not None:
            self._store.delete_password(self._target(slot), SERVICE)


_KEYCHAINS: dict[str, Callable[[str], PassphraseStore]] = {
    "darwin": KeychainPassphrases,
    "win32": CredentialManagerPassphrases,
}
KEYCHAIN_PLATFORMS = frozenset(_KEYCHAINS)
"""Systems with a keychain for the passphrase."""


def keychain_passphrases(vault_id: str) -> PassphraseStore:
    """The keychain of this system for the vault `vault_id`."""
    keychain = _KEYCHAINS.get(sys.platform)
    if keychain is None:
        raise PassphraseError("A keychain passphrase store needs macOS or Windows.")
    return keychain(vault_id)
