"""Envelope encryption: a data key for the values, a passphrase for the key."""

import base64
import json
import os
from dataclasses import dataclass
from typing import NamedTuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

KEY_BYTES = 32
NONCE_BYTES = 12
SALT_BYTES = 16
_WRAP_AAD = b"appkit-vault/data-key"


class DecryptionError(Exception):
    """Wrong key, or the stored bytes were changed."""


class Sealed(NamedTuple):
    nonce: bytes
    ciphertext: bytes


@dataclass(frozen=True)
class WrappedKey:
    """The data key, encrypted with a key derived from the passphrase."""

    salt: bytes
    nonce: bytes
    ciphertext: bytes
    n: int = 2**15
    r: int = 8
    p: int = 1

    def to_json(self) -> str:
        return json.dumps(
            {
                "salt": base64.b64encode(self.salt).decode(),
                "nonce": base64.b64encode(self.nonce).decode(),
                "ciphertext": base64.b64encode(self.ciphertext).decode(),
                "n": self.n,
                "r": self.r,
                "p": self.p,
            }
        )

    @classmethod
    def from_json(cls, raw: str) -> WrappedKey:
        data = json.loads(raw)
        return cls(
            salt=base64.b64decode(data["salt"]),
            nonce=base64.b64decode(data["nonce"]),
            ciphertext=base64.b64decode(data["ciphertext"]),
            n=data["n"],
            r=data["r"],
            p=data["p"],
        )


class DataCipher:
    """AES-256-GCM with a fresh nonce per value and caller supplied AAD."""

    def __init__(self, data_key: bytes) -> None:
        self._aead = AESGCM(data_key)

    def encrypt(self, plaintext: str, aad: bytes) -> Sealed:
        nonce = os.urandom(NONCE_BYTES)
        return Sealed(nonce, self._aead.encrypt(nonce, plaintext.encode(), aad))

    def decrypt(self, sealed: Sealed, aad: bytes) -> str:
        try:
            return self._aead.decrypt(sealed.nonce, sealed.ciphertext, aad).decode()
        except InvalidTag as exc:
            raise DecryptionError("Cannot decrypt the value") from exc


def generate_data_key() -> bytes:
    return AESGCM.generate_key(bit_length=KEY_BYTES * 8)


def _derive(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    kdf = Scrypt(salt=salt, length=KEY_BYTES, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode())


def wrap_key(data_key: bytes, passphrase: str) -> WrappedKey:
    salt = os.urandom(SALT_BYTES)
    nonce = os.urandom(NONCE_BYTES)
    params = WrappedKey(salt, nonce, b"")
    key = _derive(passphrase, salt, params.n, params.r, params.p)
    ciphertext = AESGCM(key).encrypt(nonce, data_key, _WRAP_AAD)
    return WrappedKey(salt, nonce, ciphertext)


def unwrap_key(wrapped: WrappedKey, passphrase: str) -> bytes:
    key = _derive(passphrase, wrapped.salt, wrapped.n, wrapped.r, wrapped.p)
    try:
        return AESGCM(key).decrypt(wrapped.nonce, wrapped.ciphertext, _WRAP_AAD)
    except InvalidTag as exc:
        raise DecryptionError("Wrong passphrase") from exc
