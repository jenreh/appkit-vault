"""The passphrase in the macOS login keychain, and the move from files to it."""

import shlex
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest
from vault_testkit import make_settings

from appkit_vault.crypto.keyring import Keyring, KeyringError
from appkit_vault.crypto.passphrases import (
    FilePassphrases,
    KeychainPassphrases,
    PassphraseError,
)
from appkit_vault.storage.database import Database
from appkit_vault.storage.secrets import SecretService

NOT_FOUND = 44


def _option(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1] if flag in args else ""


class FakeSecurity:
    """`security` with an in-memory keychain; `-i` reads commands from stdin."""

    def __init__(self, *, broken: bool = False) -> None:
        self.items: dict[tuple[str, str], str] = {}
        self.argv: list[list[str]] = []
        self.broken = broken

    def __call__(
        self, command: Sequence[str], stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.argv.append(list(command))
        if command[1:] == ["-i"]:
            for line in (stdin or "").splitlines():
                self._run(shlex.split(line))
            return self._done(0)
        return self._run(list(command[1:]))

    def _run(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        verb, key = args[0], (_option(args, "-s"), _option(args, "-a"))
        if verb == "add-generic-password":
            if not self.broken:
                self.items[key] = _option(args, "-w")
            return self._done(0)
        if key not in self.items:
            return self._done(NOT_FOUND)
        if verb == "delete-generic-password":
            del self.items[key]
            return self._done(0)
        return self._done(0, self.items[key] + "\n")

    @staticmethod
    def _done(code: int, stdout: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], code, stdout, "")


def keychain(security: FakeSecurity) -> KeychainPassphrases:
    return KeychainPassphrases("vault-1", run=security)


def open_vault(tmp_path: Path, security: FakeSecurity | None = None) -> SecretService:
    settings = make_settings(tmp_path)
    database = Database(settings.database_path)
    files = FilePassphrases(settings.keys_dir)
    if security is None:
        keyring = Keyring(settings.keys_dir, database)
    else:
        keyring = Keyring(
            settings.keys_dir, database, keychain(security), legacy=(files,)
        )
    return SecretService(database, keyring.open(None))


class TestKeychainStore:
    def test_stage_promote_and_discard(self) -> None:
        store = keychain(FakeSecurity())

        store.stage("first")
        assert (store.current(), store.pending()) == (None, "first")

        store.promote()
        assert (store.current(), store.pending()) == ("first", None)

        store.stage("second")
        store.discard_pending()
        assert (store.current(), store.pending()) == ("first", None)

    def test_passphrase_never_appears_on_a_command_line(self) -> None:
        security = FakeSecurity()

        keychain(security).stage("top-secret")

        assert all("top-secret" not in part for argv in security.argv for part in argv)

    def test_a_write_that_did_not_land_is_an_error(self) -> None:
        with pytest.raises(PassphraseError, match="keychain"):
            keychain(FakeSecurity(broken=True)).stage("lost")


class TestMoveToKeychain:
    def test_file_passphrase_moves_into_the_keychain(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("db-password", "s3cret")
        security = FakeSecurity()

        moved = open_vault(tmp_path, security)

        assert moved.get("db-password").value == "s3cret"
        assert not (tmp_path / "keys" / "passphrase").exists()
        assert keychain(security).current() is not None

    def test_restart_reads_the_keychain(self, tmp_path: Path) -> None:
        security = FakeSecurity()
        open_vault(tmp_path, security).set("a", "1")

        assert open_vault(tmp_path, security).get("a").value == "1"

    def test_files_alone_cannot_open_a_keychain_vault(self, tmp_path: Path) -> None:
        open_vault(tmp_path, FakeSecurity()).set("a", "1")

        with pytest.raises(KeyringError, match="cannot unlock"):
            open_vault(tmp_path, FakeSecurity())
