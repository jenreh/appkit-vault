"""The passphrase in the system keychain, and the move from files to it."""

import shlex
import subprocess
import sys
import types
from collections.abc import Sequence
from pathlib import Path

import pytest
from vault_testkit import make_settings

from appkit_vault.crypto.keyring import Keyring, KeyringError
from appkit_vault.crypto.passphrases import (
    CredentialManagerPassphrases,
    FilePassphrases,
    KeychainPassphrases,
    PassphraseError,
    PassphraseStore,
    keychain_passphrases,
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


class FakeCredentialManager:
    """The Windows Credential Manager as `keyring` exposes it."""

    def __init__(self, *, broken: bool = False) -> None:
        self.items: dict[tuple[str, str], str] = {}
        self.broken = broken
        self.persist = "enterprise"

    def get_password(self, service: str, username: str) -> str | None:
        return self.items.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        if not self.broken:
            self.items[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        # Like keyring: deleting what is not there is an error.
        del self.items[(service, username)]


def keychain(security: FakeSecurity) -> KeychainPassphrases:
    return KeychainPassphrases("vault-1", run=security)


def credential_manager(store: FakeCredentialManager) -> CredentialManagerPassphrases:
    return CredentialManagerPassphrases("vault-1", store=store)


SYSTEM_STORES = {
    "macos": lambda broken: keychain(FakeSecurity(broken=broken)),
    "windows": lambda broken: credential_manager(FakeCredentialManager(broken=broken)),
}


def open_vault(tmp_path: Path, security: FakeSecurity | None = None) -> SecretService:
    settings = make_settings(tmp_path)
    database = Database(settings.database_source)
    files = FilePassphrases(settings.keys_dir)
    if security is None:
        keyring = Keyring(settings.keys_dir, database)
    else:
        keyring = Keyring(
            settings.keys_dir, database, keychain(security), legacy=(files,)
        )
    return SecretService(database, keyring.open(None))


@pytest.fixture(params=SYSTEM_STORES)
def make_store(request: pytest.FixtureRequest) -> object:
    return SYSTEM_STORES[request.param]


class TestSystemStores:
    def test_stage_promote_and_discard(self, make_store) -> None:
        store: PassphraseStore = make_store(False)

        store.stage("first")
        assert (store.current(), store.pending()) == (None, "first")

        store.promote()
        assert (store.current(), store.pending()) == ("first", None)

        store.stage("second")
        store.discard_pending()
        assert (store.current(), store.pending()) == ("first", None)

    def test_clear_removes_both_slots(self, make_store) -> None:
        store: PassphraseStore = make_store(False)
        store.stage("first")
        store.promote()
        store.stage("second")

        store.clear()
        store.clear()

        assert (store.current(), store.pending()) == (None, None)

    def test_promote_without_a_staged_passphrase_is_an_error(self, make_store) -> None:
        with pytest.raises(PassphraseError, match="staged"):
            make_store(False).promote()

    def test_a_write_that_did_not_land_is_an_error(self, make_store) -> None:
        with pytest.raises(PassphraseError, match="Cannot write"):
            make_store(True).stage("lost")


class TestKeychainStore:
    def test_passphrase_never_appears_on_a_command_line(self) -> None:
        security = FakeSecurity()

        keychain(security).stage("top-secret")

        assert all("top-secret" not in part for argv in security.argv for part in argv)

    def test_a_write_that_did_not_land_names_the_keychain(self) -> None:
        with pytest.raises(PassphraseError, match="login keychain"):
            keychain(FakeSecurity(broken=True)).stage("lost")


class TestCredentialManagerStore:
    def test_each_slot_is_its_own_credential(self) -> None:
        store = FakeCredentialManager()
        passphrases = credential_manager(store)

        passphrases.stage("first")
        passphrases.promote()

        assert store.items == {
            ("appkit-vault/vault-1/current", "appkit-vault"): "first"
        }

    def test_a_write_that_did_not_land_names_the_credential_manager(self) -> None:
        with pytest.raises(PassphraseError, match="Credential Manager"):
            credential_manager(FakeCredentialManager(broken=True)).stage("lost")


def test_credential_manager_keeps_the_passphrase_on_this_machine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = types.ModuleType("keyring.backends.Windows")
    monkeypatch.setattr(
        backend, "WinVaultKeyring", FakeCredentialManager, raising=False
    )
    monkeypatch.setitem(sys.modules, "keyring.backends.Windows", backend)

    store = CredentialManagerPassphrases("vault-1")._store

    assert isinstance(store, FakeCredentialManager)
    assert store.persist == "local machine"


class TestKeychainOfThisSystem:
    @pytest.mark.parametrize(
        ("platform", "kind"),
        [("darwin", KeychainPassphrases), ("win32", CredentialManagerPassphrases)],
    )
    def test_picks_the_store_of_the_platform(
        self, monkeypatch: pytest.MonkeyPatch, platform: str, kind: type
    ) -> None:
        monkeypatch.setattr("sys.platform", platform)
        monkeypatch.setattr(
            "appkit_vault.crypto.passphrases._credential_manager",
            FakeCredentialManager,
        )

        assert isinstance(keychain_passphrases("vault-1"), kind)

    def test_linux_has_no_keychain(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("sys.platform", "linux")

        with pytest.raises(PassphraseError, match="macOS or Windows"):
            keychain_passphrases("vault-1")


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
