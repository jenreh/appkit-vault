---
outline: [2, 3]
sources:
  - appkit_vault/hosts.py
  - appkit_vault/cli.py
  - appkit_vault/agent/process.py
  - Dockerfile
---

# Containers

The vault listens on `127.0.0.1` only, but containers on the same machine can reach it. You can also run the vault inside a container.

## Reach the vault from a container

| Runtime | Vault URL in the container | Setup |
|---|---|---|
| Apple Container on macOS | `https://host.container.internal:8443` | [DNS rule](#apple-container-on-macos) |
| Docker Desktop or OrbStack | `https://host.docker.internal:8443` | None |
| Docker Engine or Podman on Linux | `https://localhost:8443` | [Host networking](#docker-engine-and-podman-on-linux) |

Mount `~/.config/appkit/vault-certs` into the container and point the client at its `ca.pem`, e.g. with `APPKIT_VAULT_CA_BUNDLE`.

### Apple Container on macOS

Forward the name to the Mac's loopback address. Run once on the Mac:

```bash
sudo container system dns create host.container.internal --localhost 203.0.113.113
```

> [!WARNING]
> The rule turns off iCloud Private Relay, and macOS drops it on every restart. Run the command again after a restart.

### Docker Engine and Podman on Linux

A container on the default network cannot reach the host's `127.0.0.1`. Use host networking:

```bash
docker run --network host ...
```

In a compose file, set `network_mode: host` on the service.

## Run the vault inside a devcontainer

Then only that container reaches it, at `https://localhost:8443`.

```bash
uv tool install appkit-vault
appkit-vault agent install
```

The background process stops with the container. Add `appkit-vault agent install` to `postStartCommand` in `devcontainer.json`.

> [!IMPORTANT]
> Keep `~/.config/appkit-vault` on a volume, or a rebuild deletes every secret.

## Run the vault as a container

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

The passphrase lives in the keys volume. A copy of the data volume alone cannot be decrypted. A copy of both can, see [Security](security.md).
