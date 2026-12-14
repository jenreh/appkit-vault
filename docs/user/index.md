---
outline: [2, 3]
sources:
  - appkit_vault/cli.py
  - appkit_vault/config.py
  - appkit_vault/agent/
  - appkit_vault/tls.py
  - appkit_vault/hosts.py
  - Dockerfile
---

# Get started

Five steps: create a GitHub OAuth app, install, configure, start, and trust the certificate. With containers, also read [Containers](#containers).

> [!WARNING]
> The vault is for development only. Do not use it in production.

Commands are for macOS and Linux. Where Windows differs, the PowerShell command follows. `~` is your home folder, on Windows `C:\Users\<name>`.

## Create the GitHub OAuth app

You sign in with GitHub, so the vault needs the client ID of a GitHub OAuth app.

1. On GitHub, open **Settings > Developer settings > OAuth Apps > New OAuth App**.
2. Enter any homepage and callback URL, e.g. `https://localhost:8443`. The vault never uses the callback.
3. Check **Enable Device Flow** and save. You do not need a client secret.

## Install the vault

It needs Python 3.14.

```bash
uv tool install appkit-vault
```

With pipx, run `pipx install appkit-vault` instead. To upgrade, run `uv tool upgrade appkit-vault` or `pipx upgrade appkit-vault`.

> [!TIP]
> To try the vault without installing it, run `uvx appkit-vault serve`.

## Configure the vault

Create the settings folder:

```bash
mkdir -p ~/.config/appkit-vault
```

On Windows:

```powershell
New-Item -ItemType Directory -Force "$HOME\.config\appkit-vault"
```

Put these lines into `~/.config/appkit-vault/vault.env`:

```bash
VAULT_GITHUB_CLIENT_ID=<client id>
VAULT_ALLOWED_PRINCIPALS=github:<your login>
```

The vault reads the file on every start. An environment variable wins over the file. See [all settings](settings.md).

## Start the vault

| To | Run |
|---|---|
| Run in this terminal | `appkit-vault serve` |
| Run in the background | `appkit-vault agent install` |
| Check the background vault | `appkit-vault agent status` |
| Stop and remove it | `appkit-vault agent uninstall` |

The log is in `~/.config/appkit-vault/logs/vault.log`.

| System | `agent install` sets up | Starts |
|---|---|---|
| macOS | A launchd agent | At login. Restarts if it stops. |
| Windows | A Task Scheduler task `appkit-vault`, no admin rights needed | At logon. Restarts after a failure. |
| Linux | A detached process | Now. It stops when the machine or container stops, so run `agent install` again after a restart, e.g. from `postStartCommand`. |

> [!IMPORTANT]
> The service runs the vault with the Python that ran `agent install`. Install with `uv tool install` or `pipx` first. Do not use `uvx appkit-vault agent install`: `uv` may delete its cache folder, and the service then cannot start.

After an upgrade, run `appkit-vault agent install` again to restart on the new version.

## Trust the certificate

On its first start the vault creates a certificate authority (CA) in `~/.config/appkit/vault-certs/ca.pem`. Trust it so browsers stop warning. Applications do not need this, because you give them the CA file, see [Use the vault](use.md).

> [!NOTE]
> Trusting this CA is safe. The vault throws its private key away right after signing, and the CA may only sign for `localhost`, `127.0.0.1`, `::1`, `host.container.internal`, `host.docker.internal` and the names in `VAULT_ALLOWED_HOSTS`.

The vault issues a new CA about 30 days before the old one expires, after you delete the keys folder, and when the list of names changes. Trust the new one then.

### macOS

```bash
security add-trusted-cert -r trustRoot -p ssl -k ~/Library/Keychains/login.keychain-db ~/.config/appkit/vault-certs/ca.pem
```

macOS may ask for your password. Chrome and Safari use the CA at once. Firefox uses it by default, through `security.enterprise_roots.enabled` in `about:config`.

### Windows

```powershell
certutil -user -addstore Root "$HOME\.config\appkit\vault-certs\ca.pem"
```

Confirm the dialog. Edge and Chrome use the CA at once. Firefox uses it while `security.enterprise_roots.enabled` is `true` in `about:config`.

### Linux

Each consumer has its own store.

| For | Do this |
|---|---|
| Chrome and Chromium | Run the `certutil` command below. It comes from `libnss3-tools` (Debian, Ubuntu) or `nss-tools` (Fedora). |
| Firefox | **Settings > Privacy & Security > View Certificates > Authorities > Import**, then choose `ca.pem`. |
| `curl` and other tools, Debian and Ubuntu | Run the `update-ca-certificates` commands below. |
| `curl` and other tools, Fedora | Copy `ca.pem` to `/etc/pki/ca-trust/source/anchors/` and run `sudo update-ca-trust`. |

```bash
certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n appkit-vault -i ~/.config/appkit/vault-certs/ca.pem
```

```bash
sudo cp ~/.config/appkit/vault-certs/ca.pem /usr/local/share/ca-certificates/appkit-vault.crt
sudo update-ca-certificates
```

## Containers

The vault listens on `127.0.0.1` only, but containers on the same machine can reach it. You can also run the vault inside a container.

### Reach the vault from a container

| Runtime | Vault URL in the container | Setup |
|---|---|---|
| Apple Container on macOS | `https://host.container.internal:8443` | Forward the name to the Mac, see below. |
| Docker Desktop or OrbStack | `https://host.docker.internal:8443` | None |
| Docker Engine or Podman on Linux | `https://localhost:8443` | Host networking: `docker run --network host`, or `network_mode: host` in a compose file. A container on the default network cannot reach the host's `127.0.0.1`. |

Mount `~/.config/appkit/vault-certs` into the container and point the client at its `ca.pem`.

For Apple Container, run once on the Mac:

```bash
sudo container system dns create host.container.internal --localhost 203.0.113.113
```

> [!WARNING]
> The rule turns off iCloud Private Relay, and macOS drops it on every restart. Run the command again after a restart.

### Run the vault inside a devcontainer

Then only that container reaches it, at `https://localhost:8443`. Install and start it as on [Linux](#start-the-vault), and add `appkit-vault agent install` to `postStartCommand` in `devcontainer.json`.

> [!IMPORTANT]
> Keep `~/.config/appkit-vault` on a volume, or a rebuild deletes every secret.

### Run the vault as a container

There is no published image. Build it from the repository:

```bash
git clone https://github.com/jenreh/appkit-vault.git
docker build -t appkit/vault appkit-vault
```

Start it on macOS and Linux:

```bash
docker run -d --name appkit-vault -p 127.0.0.1:8443:8443 \
  -e VAULT_GITHUB_CLIENT_ID=<client id> \
  -v "$HOME/.config/appkit-vault/data:/data" \
  -v "$HOME/.config/appkit-vault/keys:/keys" \
  -v "$HOME/.config/appkit/vault-certs:/certs" \
  appkit/vault
```

On Windows:

```powershell
docker run -d --name appkit-vault -p 127.0.0.1:8443:8443 `
  -e VAULT_GITHUB_CLIENT_ID=<client id> `
  -v "$HOME\.config\appkit-vault\data:/data" `
  -v "$HOME\.config\appkit-vault\keys:/keys" `
  -v "$HOME\.config\appkit\vault-certs:/certs" `
  appkit/vault
```

> [!IMPORTANT]
> In a container the vault listens on all addresses. Always publish the port on `127.0.0.1` as shown. Outside a container, `serve --host` refuses non-loopback addresses.

The passphrase lives in the keys volume, so keep it apart from the data volume, see [What is protected](settings.md#what-is-protected).

## Next steps

[Use the vault](use.md) from an application, the command line or the browser.
