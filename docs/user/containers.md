---
outline: [2, 3]
sources:
  - appkit_vault/agent/container_dns.py
  - appkit_vault/agent/doctor.py
  - appkit_vault/hosts.py
  - Dockerfile
---

# Containers

Inside a container, `localhost` is the container itself, so most containers reach the vault on the host under another name. You can also run the vault [in a devcontainer](#run-the-vault-in-a-devcontainer) or [as a container](#run-the-vault-as-a-container).

## Reach the vault from a container

![Each container runtime reaches the vault on 127.0.0.1 under its own host name](../diagrams/container-access.svg)

| Runtime | Vault URL in the container | Setup |
|---|---|---|
| Docker Desktop, OrbStack | `https://host.docker.internal:8443` | None |
| Podman on macOS and Windows | `https://host.containers.internal:8443` | None |
| Apple Container, also through socktainer | `https://host.container.internal:8443` | [DNS rule](#apple-container) |
| Docker Engine in WSL2 | `https://localhost:8443` | [Mirrored networking](#docker-engine-in-wsl2) and host networking |
| Docker Engine or Podman on Linux | `https://localhost:8443` | Host networking |

For host networking, use `docker run --network host`, or `network_mode: host` in a compose file. Without it, these containers cannot reach the `127.0.0.1` of the host.

Mount `~/.config/appkit/vault-certs` into the container and point the client at its `ca.pem`. Then check your setup:

```bash
appkit-vault doctor
```

In a [checkout of the repository](../developer/index.md#set-up-a-checkout), `task container-check` also calls the vault from a container. It picks the host name from the docker context. Set `VAULT_HOST=<name>` to try another one.

### Apple Container

Apple Container reaches the Mac only through a DNS rule that redirects `host.container.internal` to `127.0.0.1`. Install it together with the agent:

```bash
appkit-vault agent install --container-dns
```

This asks for your password once with `sudo`. It does two things:

1. It runs `container system dns create host.container.internal --localhost <address>`, unless the rule exists. The address is `VAULT_CONTAINER_DNS_IP`, by default `203.0.113.113`, a documentation address that no real network uses.
2. It installs the LaunchDaemon `/Library/LaunchDaemons/de.rehpoehler.appkit-vault.container-dns.plist`. The rule's files survive a restart, but macOS starts with the packet filter (pf) off, so the redirect is dead after every restart. At each boot the daemon loads the redirect again and turns pf on. It runs only `/sbin/pfctl` on files in `/etc`, never the `container` program.

`appkit-vault agent status` shows whether the rule is active. `appkit-vault agent uninstall` removes the daemon and the rule. pf stays on until the next restart.

> [!WARNING]
> While pf redirects the name, iCloud Private Relay is off.

> [!NOTE]
> Apple Container makes `/etc/resolv.conf` in the container readable by root only. A process that runs as another user cannot resolve any name, so it fails with "Could not resolve host". Run such containers with `--user 0`, or ask the image for a root user.

### Docker Engine in WSL2

Docker Engine installed inside WSL2 can reach the Windows `127.0.0.1` only in mirrored networking mode (Windows 11 22H2 or later). Add to `%UserProfile%\.wslconfig`:

```ini
[wsl2]
networkingMode=mirrored
```

Run `wsl --shutdown`, then start containers with `--network host` and use `https://localhost:8443`. WSL supports `127.0.0.1` only, not `::1`. The Microsoft docs do not cover Docker Engine itself, so check the connection with `curl` in the container.

## Run the vault in a devcontainer

Only that container can then reach the vault, at `https://localhost:8443`. [Install and start it](index.md) as on Linux, and add `appkit-vault agent install` to `postStartCommand` in `devcontainer.json`.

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

The keys volume holds the passphrase, so keep it [apart from the data volume](settings.md#what-is-protected).
