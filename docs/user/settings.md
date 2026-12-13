---
sources:
  - appkit_vault/config.py
  - appkit_vault/auth/identity.py
  - appkit_vault/factory.py
---

# Settings and access

Set these as environment variables or in `~/.config/appkit-vault/vault.env`. An environment variable wins over the file. Restart the vault after a change.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_GITHUB_CLIENT_ID` | none, required | Client ID of the GitHub OAuth app. |
| `VAULT_ALLOWED_PRINCIPALS` | empty | Who may sign in, see [below](#who-may-sign-in). |
| `VAULT_ALLOWED_HOSTS` | empty | Extra host names for the vault, comma separated. |
| `VAULT_PASSPHRASE_STORE` | `keychain` on macOS and Windows, `file` on Linux | Where the generated passphrase lives. |
| `VAULT_DATA_DIR` | `~/.config/appkit-vault/data` | Encrypted secrets, owner, token hashes. |
| `VAULT_KEYS_DIR` | `~/.config/appkit-vault/keys` | Token signing key, TLS key, and the passphrase on Linux. |
| `VAULT_CERTS_DIR` | `~/.config/appkit/vault-certs` | `ca.pem` for clients. |
| `VAULT_LOG_LEVEL` | `INFO` | Log level of `appkit-vault serve`. |

`appkit-vault serve --data-dir <folder>` puts the data, keys and certs folders below another folder.

## Where the passphrase lives

| System | Store |
|---|---|
| macOS | Login keychain, item `appkit-vault` |
| Windows | Credential Manager, generic credential `appkit-vault/<vault id>/current`. It stays on this machine and does not roam. |
| Linux | Keys folder. `VAULT_PASSPHRASE_STORE=keychain` is refused. |

With `VAULT_PASSPHRASE_STORE=file` the passphrase lives in the keys folder on every system. A passphrase file from an older version moves into the keychain on the next start.

On macOS and Linux the data and keys folders are readable by your user only. On Windows the normal permissions of your user folder apply.

## Who may sign in

`VAULT_ALLOWED_PRINCIPALS` is a comma separated list of `github:<login>` entries.

- **Empty list:** only the owner may sign in. The owner is the first account that ever signed in.
- **Owner is kept:** the vault records the owner even when a list is set, so losing the variable later does not open the vault to the next account.
- **Names are pinned:** each name is tied to the GitHub account that first signs in with it. GitHub reuses renamed and deleted names, and the vault refuses such a new account.
- **Removal is immediate:** remove a name and restart, and that account's logins end.

> [!NOTE]
> Every allowed account can read and write every secret. There are no roles.
