---
sources:
  - appkit_vault/crypto/
  - appkit_vault/storage/
---

# Encryption and storage

## Envelope encryption

Two layers of keys protect a value.

![The passphrase unlocks the data key, and the data key decrypts the secret values](../diagrams/key-layers.svg)

- One random data key encrypts every value with AES-256-GCM and a fresh nonce. The associated data is the name and the version, so a value moved to another row does not decrypt.
- The vault derives a key from the passphrase with scrypt and encrypts ("wraps") the data key with it. `vault_meta` holds the wrapped key.

## Unlock the data key

`Keyring.open()` in `crypto/keyring.py` unlocks the data key. It tries these passphrases in this order:

1. The current passphrase of the passphrase store.
2. A staged passphrase from a rotation that did not finish.
3. Passphrases from a legacy store, and `VAULT_INITIAL_PASSPHRASE`. After a match, the vault moves to a new passphrase at once.

## Rotate the passphrase

A rotation has three steps. If the process stops between two steps, the next start still finds a passphrase that works.

![Stage the new passphrase, save the data key wrapped with it, then promote the passphrase](../diagrams/passphrase-rotation.svg)

A file lock in the keys folder keeps two processes from rotating at the same time. On Windows the lock gives up with an error after ten seconds.

## Passphrase stores

The stores are in `crypto/passphrases.py`. `keychain_passphrases()` picks the keychain store for `sys.platform`.

| Class | Keeps the passphrase in | Notes |
|---|---|---|
| `KeychainPassphrases` | macOS login keychain | Talks to the `security` tool through stdin, so the passphrase never appears in a process list. |
| `CredentialManagerPassphrases` | Windows Credential Manager | Uses `keyring`, a dependency on Windows only. The credentials stay on the local machine and do not roam with a domain profile. |
| `FilePassphrases` | Files in the keys folder | The store on Linux and in containers. The files are read-only on macOS and Linux. On Windows the vault sets no file modes, because a read-only file could not be replaced. |

Each store has a slot for the current and one for the pending passphrase. Both keychain stores share `_SlotPassphrases`, which reads back every write.

## SQLite

`storage/database.py` opens SQLite and creates the tables on start. There are no migrations.

- Each transaction starts with `BEGIN IMMEDIATE`, so steps that read and then write cannot overlap.
- `secure_delete` is on, so SQLite overwrites purged rows.

## Tables

| Table | Holds |
|---|---|
| `vault_meta` | The wrapped data key, the vault id, the owner and the pinned accounts. |
| `secrets` | One row per secret name, with the time of deletion for soft deleted secrets. |
| `secret_versions` | The encrypted value and the properties of each version. |
| `logins` | One row per login, with the identity and whether it was revoked. |
| `refresh_tokens` | Hashes of refresh tokens and whether they were used. |
| `ui_sessions` | Hashes of web session ids, the CSRF token and the last use. |

> [!IMPORTANT]
> If you change a table, keep old databases working, because there are no migrations. `Identity.from_dict()` is one example, because it ignores fields that older versions wrote.
