---
outline: [2, 3]
sources:
  - appkit_vault/config.py
  - appkit_vault/auth/identity.py
  - appkit_vault/factory.py
  - appkit_vault/crypto/
  - appkit_vault/guard.py
  - appkit_vault/cli.py
---

# Settings and security

## Settings

Set these as environment variables or in `~/.config/appkit-vault/vault.env`. An environment variable wins over the file. Restart the vault after a change.

| Variable | Default | Meaning |
|---|---|---|
| `VAULT_GITHUB_CLIENT_ID` | none, required | Client ID of the GitHub OAuth app. |
| `VAULT_ALLOWED_PRINCIPALS` | empty | Who may sign in, see [below](#who-may-sign-in). |
| `VAULT_ALLOWED_HOSTS` | empty | Extra host names for the vault, comma separated. |
| `VAULT_CONTAINER_DNS_IP` | `203.0.113.113` | IPv4 address that Apple Container redirects to `127.0.0.1`. Change it only if your network uses it, then [install the DNS rule](containers.md#apple-container) again. |
| `VAULT_PASSPHRASE_STORE` | `keychain` on macOS and Windows, `file` on Linux | Where the generated passphrase lives, see [below](#encryption). |
| `VAULT_PASSPHRASE_FILE`, `VAULT_PASSPHRASE` | empty | Your own passphrase instead of a generated one, see [Use PostgreSQL](postgresql.md). |
| `VAULT_DATABASE_URL` | empty | PostgreSQL instead of the SQLite file, see [Use PostgreSQL](postgresql.md). |
| `VAULT_DATA_DIR` | `~/.config/appkit-vault/data` | Encrypted secrets, owner, token hashes, public keys of passkeys. |
| `VAULT_KEYS_DIR` | `~/.config/appkit-vault/keys` | Token signing key, TLS key, and the passphrase on Linux. |
| `VAULT_CERTS_DIR` | `~/.config/appkit/vault-certs` | `ca.pem` for clients. |
| `VAULT_LOG_LEVEL` | `INFO` | Log level of `appkit-vault serve`. |

`appkit-vault serve --data-dir <folder>` puts the data, keys and certs folders below another folder.

On macOS and Linux the data and keys folders are readable by your user only. On Windows the normal permissions of your user folder apply.

## Who may sign in

`VAULT_ALLOWED_PRINCIPALS` is a comma separated list of `github:<login>` entries.

- **Empty list:** only the owner may sign in. The owner is the first account that ever signed in.
- **Owner is kept:** the vault records the owner even when a list is set, so losing the variable later does not open the vault to the next account.
- **Names are pinned:** each name is tied to the GitHub account that first signs in with it. GitHub reuses renamed and deleted names, and the vault refuses such a new account.
- **Removal is immediate:** remove a name and restart, and that account's logins end.

- **Passkeys follow the same rules:** a [passkey](use.md#sign-in-with-a-passkey) stands for the GitHub account that added it, and stops working when that account may no longer sign in. The vault does not ask GitHub again when you use one.

> [!NOTE]
> Every allowed account can read and write every secret. There are no roles.

## Encryption

One data key encrypts every value with AES-256-GCM. A random passphrase protects the data key. The vault generates the passphrase and never shows it.

![The passphrase unlocks the data key, and the data key decrypts the secret values](../diagrams/key-layers.svg)

| System | The passphrase lives in |
|---|---|
| macOS | The login keychain, item `appkit-vault`. |
| Windows | The Credential Manager, generic credential `appkit-vault/<vault id>/current`. It stays on this machine and does not roam. |
| Linux | The keys folder. `VAULT_PASSPHRASE_STORE=keychain` is refused. |

With `VAULT_PASSPHRASE_STORE=file` the passphrase lives in the keys folder on every system. A passphrase file from an older version moves into the keychain on the next start.

> [!WARNING]
> Secret names, content types, tags and dates are not encrypted.

To replace the passphrase, run:

```bash
appkit-vault rotate-key
```

The values stay as they are, because the passphrase only protects the data key.

## What is protected

| Situation | Result |
|---|---|
| A copy of `~/.config/appkit-vault` (backup, sync) on macOS or Windows | Unreadable. The passphrase is not in the copy. |
| A copy of `~/.config/appkit-vault` on Linux, or with `VAULT_PASSPHRASE_STORE=file` | Readable. The keys folder holds the passphrase. |
| A program running as your user | Can use your cached login and read every secret. |
| Another machine on the network | No access. The vault listens on `127.0.0.1`. |
| A web page you visit | Blocked by the `Host` and `Origin` checks. |

If your keys folder holds the passphrase, anyone with the keys and data folders can read every secret. Keep `~/.config/appkit-vault/keys` out of synced folders, and back it up apart from the data folder.

## Troubleshooting

| Problem | Fix |
|---|---|
| The vault asks for `VAULT_GITHUB_CLIENT_ID` | [Create the OAuth app](index.md#create-the-github-oauth-app) and add its client ID to `vault.env`. |
| The vault cannot unlock the secret store | The passphrase is missing. Restore the keys folder, the keychain item or the Credential Manager entry, or [reset the vault](#reset-the-vault). |
| The browser warns about the certificate | Run `appkit-vault trust` and restart the browser. Do this again after each new CA. See [The certificate](run.md#the-certificate). |
| `403` with "host is not allowed" | Add the name to `VAULT_ALLOWED_HOSTS`, restart the vault, and run `appkit-vault trust` again. |
| A container cannot reach the vault | Run `appkit-vault doctor` and check the [URL and setup for your runtime](containers.md#reach-the-vault-from-a-container). |
| The background vault is gone after a restart on Linux | Expected, see [The background vault](run.md#the-background-vault). Run `appkit-vault agent install` again. |
| The background vault does not start | Read `~/.config/appkit-vault/logs/vault.log`. On Windows, also check the task `appkit-vault` in Task Scheduler. |
| **Sign in with a passkey** is missing | No passkey was added for this host name yet. Sign in with GitHub and [add one](use.md#sign-in-with-a-passkey). |
| A client gets `401` | [Sign in again](azure-key-vault.md#get-an-access-token). The login expired, or your account left the [allow list](#who-may-sign-in). |

### Reset the vault

> [!CAUTION]
> This deletes every secret. You cannot undo it.

1. Stop the vault:

   ```bash
   appkit-vault agent uninstall
   ```

2. Remove the passphrase. Skip this on Linux, where it is in the keys folder.

   On macOS:

   ```bash
   security delete-generic-password -s appkit-vault -a "$(sqlite3 ~/.config/appkit-vault/data/vault.db "select value from vault_meta where key='vault_id'")/current"
   ```

   On Windows, remove every generic credential that starts with `appkit-vault/`. Use **Credential Manager > Windows Credentials**, or PowerShell:

   ```powershell
   cmdkey /list | Select-String -Pattern 'appkit-vault/\S+' -AllMatches | ForEach-Object { $_.Matches.Value } | ForEach-Object { cmdkey /delete:$_ }
   ```

3. Delete the data and keys folders:

   ```bash
   rm -r ~/.config/appkit-vault/data ~/.config/appkit-vault/keys
   ```

   On Windows:

   ```powershell
   Remove-Item -Recurse -Force "$HOME\.config\appkit-vault\data", "$HOME\.config\appkit-vault\keys"
   ```

4. Start the vault again and sign in your clients again.
