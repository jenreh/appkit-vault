"""Where the generated passphrase lives: the macOS login keychain or key files.

A rotation first stages the new passphrase, then re-wraps the data key, then
promotes it. A crash between two steps leaves a passphrase that still unlocks.
"""

import subprocess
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


def _security(
    command: Sequence[str], stdin: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603
        list(command), input=stdin, capture_output=True, text=True, check=False
    )


class KeychainPassphrases:
    """Generic passwords in the login keychain, written through `security -i`.

    The passphrase goes to `security` on stdin, never on its command line, so
    other processes cannot read it from the process list. Backups of the vault
    folder no longer contain what unlocks the secrets.
    """

    def __init__(self, vault_id: str, *, run: Runner = _security) -> None:
        self._vault_id = vault_id
        self._run = run

    def current(self) -> str | None:
        return self._find("current")

    def pending(self) -> str | None:
        return self._find("pending")

    def stage(self, passphrase: str) -> None:
        self._add("pending", passphrase)

    def promote(self) -> None:
        staged = self.pending()
        if staged is None:
            raise PassphraseError("No staged passphrase in the login keychain.")
        self._add("current", staged)
        self.discard_pending()

    def discard_pending(self) -> None:
        self._delete("pending")

    def clear(self) -> None:
        self._delete("pending")
        self._delete("current")

    def _account(self, slot: str) -> str:
        return f"{self._vault_id}/{slot}"

    def _find(self, slot: str) -> str | None:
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

    def _add(self, slot: str, passphrase: str) -> None:
        # Generated passphrases are url-safe, so they need no quoting here.
        command = (
            f"add-generic-password -U -s {SERVICE} -a {self._account(slot)} "
            f"-l '{SERVICE} passphrase' -w {passphrase}\n"
        )
        self._run(["security", "-i"], command)
        if self._find(slot) != passphrase:
            raise PassphraseError(
                "Cannot write the passphrase to the login keychain; is it unlocked?"
            )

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
