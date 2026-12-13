# appkit-vault: the local secret store

`appkit-vault` is a secret store for development that speaks the Azure Key Vault
secrets API. It runs on your Mac, answers only the local machine and keeps every
value encrypted on disk. Containers on the same Mac can reach it too. It is not
meant for production.

Applications read it through `appkit-commons` with `SECRET_PROVIDER=appkit_vault`
or `SECRET_PROVIDER=azure`. Both use the same Azure Key Vault client as a real
Key Vault; only the URL decides where the secrets come from.

## Create the GitHub OAuth app

The vault has no passwords. You sign in with GitHub, and the vault issues its own
tokens. It needs the client ID of a GitHub OAuth app.

1. GitHub: Settings > Developer settings > OAuth Apps > New OAuth App.
2. Any homepage and callback URL will do, for example `https://localhost:8443`.
   The vault never uses the callback.
3. Check **Enable Device Flow** and save. No client secret is needed.

## Install and start it

Install the command once. From a checkout of this repository:

```bash
task tool:install
```

Put the settings in `~/.config/appkit/vault-server/vault.env`. The vault reads this file
on every start, and real environment variables win over it.

```bash
VAULT_GITHUB_CLIENT_ID=<client id>
VAULT_ALLOWED_PRINCIPALS=github:<your login>
```

`VAULT_ALLOWED_PRINCIPALS` is a comma separated list of `github:<login>` entries.
If it is empty, only the owner may sign in. The owner is the first account that
ever signed in, also when a list was set at that time, so losing the variable
does not open the vault to other accounts.

Each listed name is tied to the GitHub account that signs in with it first.
GitHub gives renamed and deleted names to new accounts; such an account is
refused even though its name is on the list.

On macOS the vault keeps its passphrase in your login keychain (item
`appkit-vault`). Set `VAULT_PASSPHRASE_STORE=file` to keep it in the keys folder
instead, as on Linux and in containers. A passphrase file from an older version
moves into the keychain on the next start.

Start it in a terminal:

```bash
appkit-vault serve
```

Or let macOS start it at login and keep it running:

```bash
appkit-vault agent install
```

`appkit-vault agent status` and `appkit-vault agent uninstall` check and remove
the agent. Its log is `~/.config/appkit/vault-server/logs/vault.log`.

| Folder | Holds |
|---|---|
| `~/.config/appkit/vault-server/data` | Encrypted secrets, owner, token hashes |
| `~/.config/appkit/vault-server/keys` | Token signing key, TLS key (and the passphrase outside macOS) |
| `~/.config/appkit/vault-certs` | `ca.pem`, the public CA certificate for clients |

`appkit-vault serve --data-dir <folder>` keeps all three below another folder.

## Trust the certificate

The vault creates its own certificate authority on the first start. Browsers
warn about it until you trust it once:

```bash
task trust
```

This adds `~/.config/appkit/vault-certs/ca.pem` to your login keychain. Chrome and Safari
use it at once. Firefox uses it while `security.enterprise_roots.enabled` is
`true` in `about:config`, which is the default on macOS.

Trusting this CA is safe. Its private key is thrown away after signing, and it
may only sign for `localhost`, `127.0.0.1`, `::1`, `host.container.internal`,
`host.docker.internal` and the names in `VAULT_ALLOWED_HOSTS`. When the vault
issues a new certificate (after about two years, after deleting the keys folder,
or when the host list changes), run `task trust` again.

## Reach it from a container

The vault listens on `127.0.0.1` only. Apple Container can forward a name to the
host's loopback. Run this once on the Mac:

```bash
sudo container system dns create host.container.internal --localhost 203.0.113.113
```

Containers then reach the vault at `https://host.container.internal:8443`. Two
limits come from macOS: the rule disables iCloud Private Relay, and it is lost on
every restart of the Mac, so run the command again after a restart.

With Docker Desktop or OrbStack use `https://host.docker.internal:8443` instead.
Mount `~/.config/appkit/vault-certs` into the container and point the client at its
`ca.pem`.

## Use it from an application

`appkit-commons[azure,cli]` contains the client and the `appkit-secrets` command.

```bash
export SECRET_PROVIDER=appkit_vault
export APPKIT_VAULT_CA_BUNDLE="$HOME/.config/appkit/vault-certs/ca.pem"
# APPKIT_VAULT_URL defaults to https://localhost:8443
appkit-secrets login
appkit-secrets list
```

`SECRET_PROVIDER=azure` with `AZURE_KEY_VAULT_URL=https://localhost:8443` works the
same way. A real `*.vault.azure.net` URL keeps using your Azure login. Both names
share one login when they point at the same vault.

The login lasts 30 days from its last use. A `SECRET_NAMESPACE` per project keeps
several projects apart in one vault.

The web interface is at <https://localhost:8443/ui>. It shows a GitHub device code
to sign in, then lists, creates and edits secrets, reveals and copies values, and
recovers or purges deleted secrets.

## Run it in a container instead

```bash
docker build -t appkit/vault .
```

```bash
docker run -d --name appkit-vault -p 127.0.0.1:8443:8443 \
  -e VAULT_GITHUB_CLIENT_ID=<client id> \
  -v "$HOME/.config/appkit/vault-server/data:/data" \
  -v "$HOME/.config/appkit/vault-server/keys:/keys" \
  -v "$HOME/.config/appkit/vault-certs:/certs" \
  appkit/vault
```

## What it protects and what it does not

Each value is encrypted with AES-256-GCM. The data key is wrapped with a random
passphrase that the vault generates on the first start and never shows. On macOS
it lives in the login keychain, elsewhere in the keys folder.
`appkit-vault rotate-key` replaces it.

| Situation | Result |
|---|---|
| Someone gets a copy of `~/.config/appkit` (backup, sync) on macOS | Values cannot be decrypted: the passphrase is in the keychain |
| Someone gets the data **and** the passphrase | Everything can be read |
| A program runs as your user | It can use your cached login and read every secret |
| Another machine on the network | No access: the vault listens on `127.0.0.1` |
| A web page you visit | Blocked by the `Host` and `Origin` checks |

- Secret names, content types, tags and dates are **not** encrypted.
- Every allowed account can read and write every secret. There are no roles.
- Removing an entry from `VAULT_ALLOWED_PRINCIPALS` and restarting the vault ends
  that account's logins.
- `serve --host` accepts a non-loopback address only inside a Linux container.

## Reset

This deletes every stored secret. Stop the vault first.

```bash
appkit-vault agent uninstall
```

On macOS remove the passphrase from the keychain first; it is found through the
vault id in the database:

```bash
security delete-generic-password -s appkit-vault -a "$(sqlite3 ~/.config/appkit/vault-server/data/vault.db "select value from vault_meta where key='vault_id'")/current"
```

```bash
rm -r ~/.config/appkit/vault-server/data ~/.config/appkit/vault-server/keys
```

Then start the vault again and run `appkit-secrets login`.
