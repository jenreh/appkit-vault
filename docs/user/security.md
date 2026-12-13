---
sources:
  - appkit_vault/crypto/
  - appkit_vault/guard.py
  - appkit_vault/cli.py
---

# Security

## Encryption

Each value is encrypted with AES-256-GCM using one data key. The data key is encrypted with a random passphrase that the vault generates and never shows. The passphrase lives in the login keychain on macOS, the Credential Manager on Windows, and the keys folder on Linux.

> [!WARNING]
> Secret names, content types, tags and dates are not encrypted.

## What is protected

| Situation | Result |
|---|---|
| A copy of `~/.config/appkit-vault` (backup, sync) on macOS or Windows | Unreadable. The passphrase is not in the copy. |
| A copy of `~/.config/appkit-vault` on Linux | Readable. The copy holds the passphrase. |
| The data **and** the passphrase | Readable. |
| A program running as your user | Can use your cached login and read every secret. |
| Another machine on the network | No access. The vault listens on `127.0.0.1`. |
| A web page you visit | Blocked by the `Host` and `Origin` checks. |

## Replace the passphrase

```bash
appkit-vault rotate-key
```

The values are not encrypted again, because the passphrase only protects the data key.

## Protect the keys folder

On Linux, and wherever `VAULT_PASSPHRASE_STORE=file` is set, the keys folder plus the data folder unlock every value. Keep `~/.config/appkit-vault/keys` out of backups and synced folders. If you back up the vault, store the keys folder apart from the data folder.
