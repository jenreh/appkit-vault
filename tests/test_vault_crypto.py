"""Envelope encryption, passphrase handling and what lands on disk."""

from pathlib import Path

import pytest
from vault_testkit import has_mode, make_settings, stored_bytes

from appkit_vault.crypto.envelope import (
    DataCipher,
    DecryptionError,
    generate_data_key,
    unwrap_key,
    wrap_key,
)
from appkit_vault.crypto.keyring import Keyring, KeyringError
from appkit_vault.storage.database import Database
from appkit_vault.storage.secrets import SecretService

pytestmark = pytest.mark.usefixtures("each_store")

INITIAL = "initial-passphrase"


def open_vault(tmp_path: Path, initial: str | None = INITIAL) -> SecretService:
    settings = make_settings(tmp_path)
    database = Database(settings.database_source)
    keyring = Keyring(settings.keys_dir, database)
    return SecretService(database, keyring.open(initial))


def passphrase_file(tmp_path: Path) -> Path:
    return tmp_path / "keys" / "passphrase"


class TestEnvelope:
    def test_wrap_round_trip(self) -> None:
        key = generate_data_key()

        assert unwrap_key(wrap_key(key, "pass"), "pass") == key

    def test_wrong_passphrase_fails(self) -> None:
        wrapped = wrap_key(generate_data_key(), "pass")

        with pytest.raises(DecryptionError):
            unwrap_key(wrapped, "other")

    def test_cipher_round_trip_uses_fresh_nonces(self) -> None:
        cipher = DataCipher(generate_data_key())

        first = cipher.encrypt("value", b"name\x00v1")
        second = cipher.encrypt("value", b"name\x00v1")

        assert first.nonce != second.nonce
        assert cipher.decrypt(first, b"name\x00v1") == "value"

    def test_tampered_ciphertext_and_aad_fail(self) -> None:
        cipher = DataCipher(generate_data_key())
        sealed = cipher.encrypt("value", b"name\x00v1")
        tampered = sealed._replace(
            ciphertext=bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
        )

        with pytest.raises(DecryptionError):
            cipher.decrypt(tampered, b"name\x00v1")
        with pytest.raises(DecryptionError):
            cipher.decrypt(sealed, b"name\x00v2")


class TestPassphrase:
    def test_first_start_rotates_away_from_initial(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("db-password", "s3cret")

        generated = passphrase_file(tmp_path).read_text()
        database = Database(make_settings(tmp_path).database_source)
        wrapped = database.load_wrapped_key()

        assert len(generated) >= 48
        assert has_mode(passphrase_file(tmp_path), 0o400)
        assert wrapped is not None
        with pytest.raises(DecryptionError):
            unwrap_key(wrapped, INITIAL)
        unwrap_key(wrapped, generated)

    def test_restart_needs_no_input(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("db-password", "s3cret")

        service = open_vault(tmp_path, initial=None)

        assert service.get("db-password").value == "s3cret"

    def test_first_start_without_initial_passphrase(self, tmp_path: Path) -> None:
        open_vault(tmp_path, initial=None).set("a", "b")

        assert open_vault(tmp_path, initial=None).get("a").value == "b"

    def test_interrupted_first_start_is_recovered(self, tmp_path: Path) -> None:
        settings = make_settings(tmp_path)
        database = Database(settings.database_source)
        database.save_wrapped_key(wrap_key(generate_data_key(), INITIAL))

        open_vault(tmp_path).set("a", "b")

        wrapped = database.load_wrapped_key()
        assert wrapped is not None
        with pytest.raises(DecryptionError):
            unwrap_key(wrapped, INITIAL)
        assert open_vault(tmp_path, initial=None).get("a").value == "b"

    def test_interrupted_rotation_promotes_pending_file(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("a", "b")
        current = passphrase_file(tmp_path)
        # Crash after the database was re-wrapped, before the file was renamed.
        pending = current.with_name("passphrase.new")
        pending.write_text(current.read_text())
        current.chmod(0o600)
        current.write_text("outdated")

        service = open_vault(tmp_path, initial=None)

        assert service.get("a").value == "b"
        assert not pending.exists()

    def test_rotate_key_keeps_values_readable(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("a", "b")
        before = passphrase_file(tmp_path).read_text()
        settings = make_settings(tmp_path)

        Keyring(settings.keys_dir, Database(settings.database_source)).rotate()

        assert passphrase_file(tmp_path).read_text() != before
        assert open_vault(tmp_path, initial=None).get("a").value == "b"

    def test_data_volume_alone_is_useless(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("a", "b")
        passphrase_file(tmp_path).unlink()

        with pytest.raises(KeyringError, match="cannot unlock"):
            open_vault(tmp_path)

    def test_database_holds_no_plaintext(self, tmp_path: Path) -> None:
        open_vault(tmp_path).set("db-password", "very-unique-plaintext-value")

        stored = stored_bytes(make_settings(tmp_path))

        assert b"db-password" in stored

        assert b"very-unique-plaintext-value" not in stored
