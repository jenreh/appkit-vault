---
outline: [2, 3]
sources:
  - appkit_vault/factory.py
  - appkit_vault/crypto/keyring.py
  - appkit_vault/guard.py
---

# Troubleshooting

## Common problems

| Problem | Fix |
|---|---|
| The vault asks for `VAULT_GITHUB_CLIENT_ID` | [Create the OAuth app](index.md#create-the-github-oauth-app) and add its client ID to `vault.env`. |
| The vault cannot unlock the secret store | The passphrase is missing. Restore the keys folder, the keychain item or the Credential Manager entry, or [reset the vault](#reset-the-vault). |
| The browser warns about the certificate | [Trust the certificate](index.md#trust-the-certificate), again after each new CA. |
| `403` with "host is not allowed" | Add the name to `VAULT_ALLOWED_HOSTS`, restart, and [trust the certificate](index.md#trust-the-certificate) again. |
| A container cannot reach the vault | Check the [URL for your runtime](containers.md#reach-the-vault-from-a-container). Apple Container loses its [DNS rule](containers.md#apple-container-on-macos) on every Mac restart. Docker Engine and Podman need [host networking](containers.md#docker-engine-and-podman-on-linux). |
| The background vault is gone after a restart on Linux | Expected. Run `appkit-vault agent install` again, or from `postStartCommand`. |
| The background vault does not start | Read `~/.config/appkit-vault/logs/vault.log`. On Windows, also check the task `appkit-vault` in Task Scheduler. |
| `appkit-secrets` says you are not logged in | Run `appkit-secrets login`. A login ends after 30 days without use, or when your account leaves the [allow list](settings.md#who-may-sign-in). |

## Reset the vault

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

4. Start the vault again and run `appkit-secrets login`.
