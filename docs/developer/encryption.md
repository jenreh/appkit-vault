---
sources:
  - appkit_vault/crypto/
  - appkit_vault/storage/
---

# Encryption and storage

## Envelope encryption

Two layers of keys:

- One random data key encrypts every value with AES-256-GCM and a fresh nonce. The associated data is name and version, so a value moved to another row does not decrypt.
- A scrypt key from a random, never shown passphrase wraps the data key. `vault_meta` holds the wrapped key.

## Unlock the data key

`Keyring.open()` in `crypto/keyring.py` unlocks the data key. It tries these passphrases in this order:

1. The current passphrase of the passphrase store.
2. A staged passphrase from a rotation that did not finish.
3. Passphrases from a legacy store, and `VAULT_INITIAL_PASSPHRASE`. After a match, the vault moves to a new passphrase at once.

## Rotate the passphrase

A rotation first stages the new passphrase, then saves the newly wrapped key, then promotes the staged passphrase. If the process stops between the steps, the next start still finds a passphrase that works. A file lock in the keys folder keeps two processes from rotating at the same time. On Windows the lock gives up with an error after ten seconds.

## Passphrase stores

`crypto/passphrases.py` has three passphrase stores.

- `KeychainPassphrases` keeps the passphrase in the macOS login keychain. It talks to the `security` tool through stdin, so the passphrase never appears in a process list.
- `CredentialManagerPassphrases` keeps it in the Windows Credential Manager through `keyring`, one generic credential per slot, `appkit-vault/<vault id>/current` and `.../pending`. It sets the persistence to the local machine, so the credential does not roam with a domain profile. `keyring` is a dependency on Windows only.
- `FilePassphrases` keeps it in files in the keys folder. It is the store on Linux and in containers.

Both keychain stores share `_SlotPassphrases`, which reads back every write. `keychain_passphrases()` picks the one for `sys.platform`, and `KEYCHAIN_PLATFORMS` lists the systems that have one. The files are read-only on macOS and Linux. On Windows the vault does not set file modes, because a read-only file could not be replaced.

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
