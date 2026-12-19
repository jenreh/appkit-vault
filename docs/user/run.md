---
outline: [2, 3]
sources:
  - appkit_vault/cli.py
  - appkit_vault/agent/
  - appkit_vault/tls.py
  - appkit_vault/trust.py
  - appkit_vault/hosts.py
---

# Run the vault

How to start, stop and upgrade the vault, and how its certificate works. To set it up for the first time, see [Get started](index.md).

## Start and stop

| To | Run |
|---|---|
| Run in the background | `appkit-vault agent install` |
| Check the background vault | `appkit-vault agent status` |
| Stop and remove it | `appkit-vault agent uninstall` |
| Run in this terminal instead | `appkit-vault serve` |
| Check the vault and container access | `appkit-vault doctor` |

> [!TIP]
> To try the vault without installing it, run `uvx appkit-vault serve`.

## The background vault

| System | `agent install` sets up | Starts |
|---|---|---|
| macOS | A launchd agent | At login. Restarts if it stops. |
| Windows | A Task Scheduler task `appkit-vault`, no admin rights needed | At logon. Restarts after a failure. |
| Linux | A detached process | Now. It stops when the machine or container stops, so run `agent install` again after a restart, e.g. from `postStartCommand`. |

The log is in `~/.config/appkit-vault/logs/vault.log`.

> [!IMPORTANT]
> The service runs the vault with the Python that ran `agent install`. Do not use `uvx appkit-vault agent install`, because `uv` may delete its cache folder and the service then cannot start.

## Upgrade

```bash
uv tool upgrade appkit-vault
appkit-vault agent install
```

The second command restarts the background vault on the new version. If you installed the vault with `pipx install appkit-vault`, run `pipx upgrade appkit-vault` instead of the first command.

## The certificate

On its first start the vault creates its own certificate authority (CA), `~/.config/appkit/vault-certs/ca.pem`. Run `appkit-vault trust` as your own user, without `sudo`, so that your browsers accept the vault. If you started the vault with `--data-dir`, pass the same option to `trust`.

> [!NOTE]
> Trusting this CA is safe. The vault throws its private key away right after signing, and the CA may only sign for `localhost`, `127.0.0.1`, `::1`, `host.container.internal`, `host.docker.internal`, `host.containers.internal` and the names in `VAULT_ALLOWED_HOSTS`.

The vault issues a new CA in three cases. Run `appkit-vault trust` again after each of them:

- The old CA expires in about 30 days.
- You deleted the keys folder.
- The list of names in `VAULT_ALLOWED_HOSTS` changed.

### What `trust` does

| System | What `trust` does |
|---|---|
| macOS | Adds the CA to your login keychain, for TLS only. macOS may ask for your password. Chrome, Safari and Firefox read it. |
| Windows | Adds the CA to your root certificate store. Confirm the dialog. Edge, Chrome and Firefox read it. |
| Linux | Adds the CA to the NSS database `~/.pki/nssdb`, which Chrome and Chromium read. It needs `certutil` from `libnss3-tools` (Debian, Ubuntu) or `nss-tools` (Fedora). |

Firefox on macOS and Windows reads the system store while `security.enterprise_roots.enabled` is `true` in `about:config`, which is the default.

### Other programs on Linux

On Linux, `trust` covers Chrome and Chromium only. For other programs, add the CA yourself.

| For | Do this |
|---|---|
| Firefox | **Settings > Privacy & Security > View Certificates > Authorities > Import**, then choose `ca.pem`. |
| `curl` and other tools, Debian and Ubuntu | Run the commands below. |
| `curl` and other tools, Fedora | Copy `ca.pem` to `/etc/pki/ca-trust/source/anchors/` and run `sudo update-ca-trust`. |

```bash
sudo cp ~/.config/appkit/vault-certs/ca.pem /usr/local/share/ca-certificates/appkit-vault.crt
sudo update-ca-certificates
```
