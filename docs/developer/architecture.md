---
outline: [2, 3]
sources:
  - appkit_vault/
---

# Architecture

## The package

The code is in `appkit_vault/`. Each module or folder has one concern.

| Path | Holds |
|---|---|
| `cli.py` | The `appkit-vault` command: `serve`, `rotate-key`, `healthcheck`, `add`, `update`, `delete` and `list`. It refuses a non-loopback `--host` outside a Linux container. The secret commands open the store with `open_store()` and call `SecretService`, without the server. |
| `agent/` | `appkit-vault agent install`, `uninstall` and `status`. `service.py` defines the `Service` protocol. Each system has one class: `LaunchdAgent` in `launchd.py` for macOS, `ScheduledTask` in `windows.py` for Windows, and `BackgroundProcess` in `process.py` for Linux. `container_dns.py` installs the root LaunchDaemon that keeps Apple Container's `host.container.internal` redirect alive after a reboot (`--container-dns`). `doctor.py` holds the read-only checks of `appkit-vault doctor`. |
| `config.py` | `VaultSettings`, read from `VAULT_*` variables and `vault.env`. `SERVER_HOME` (`~/.config/appkit-vault` on every system) holds settings, data, keys and logs. Only `ca.pem` goes to `~/.config/appkit/vault-certs`, which appkit clients share. |
| `factory.py` | `create_app()`, the only place that builds and connects all parts. `open_keyring()` picks the passphrase store. |
| `context.py` | `Services`, the frozen set of services that every route reaches through `request.app.state`. |
| `guard.py` | `LocalOnlyGuard`, the ASGI middleware in front of every request. It also sets the security headers. |
| `hosts.py` | `LOCAL_NAMES`, the host names the vault answers to and signs certificates for. |
| `http.py` | Request helpers: a body reader with a 64 KiB limit, an urlencoded form reader, and the bearer token. |
| `tls.py` | Creates the local CA and the server certificate, and publishes `ca.pem`. |
| `files.py` | Private folders, atomic file writes and a file lock between processes. It locks with `fcntl` on macOS and Linux and with `msvcrt` on Windows. |
| `api/` | The Key Vault REST API: `routes.py`, the JSON shapes in `schemas.py`, and the error envelope in `errors.py`. |
| `auth/` | GitHub sign in and the tokens of the vault. See [Sign in and tokens](auth.md). |
| `crypto/` | The encryption of values and the passphrase handling. See [Encryption and storage](encryption.md). |
| `storage/` | SQLite access in `database.py`, the tables in `models.py`, and `SecretService` in `secrets.py`. |
| `ui/` | The web interface: routes, Jinja2 templates and static files. It uses htmx and needs no Node build. |

### Rules between the parts

- `api/`, `auth/`, `crypto/` and `storage/` never import `ui/`. The test `tests/test_vault_layers.py` checks this.
- Routes do not build services. They get them from `Services` through `context.services`.
- The REST API and the web interface both call `SecretService`. The web interface never calls the REST API over HTTP, so both use the same checks.
- Services take a `clock` callable instead of reading the time, so tests can move time forward.
- Every file stays below 1000 lines.

### Differences between the systems

Keep code that depends on the system in one place, behind a protocol where it can be, e.g. `Service` in `agent/` and `PassphraseStore` in `crypto/`.

| Topic | macOS | Windows | Linux |
|---|---|---|---|
| Background service | launchd agent | Task Scheduler task, started with `pythonw` and `serve --log-file` | Detached process with a pid file in `~/.config/appkit-vault` |
| Passphrase store | Login keychain | Credential Manager | Files in the keys folder |
| File modes | `0700` folders, `0400` key files | Not set, the ACL of the user folder applies | `0700` folders, `0400` key files |
| File lock | `fcntl` | `msvcrt` | `fcntl` |
| `serve --host` other than loopback | Refused | Refused | Allowed only inside a container |

## How a request moves through the vault

1. `LocalOnlyGuard` checks the request. It refuses the request with `403` when the client address is not loopback or private, when the `Host` header is not a known name, or when a write request carries a foreign `Origin` header. It never reads forwarding headers.
2. FastAPI sends the request to one of four parts:
   - `/healthz` answers without a login and without data.
   - `/auth/*` handles the CLI sign in, tokens and logout.
   - `/secrets` and `/deletedsecrets` are the Key Vault API. They need a bearer token and an `api-version` query parameter.
   - `/ui` is the web interface. It needs a session cookie, and every form post needs the CSRF token.
3. The route calls a service, e.g. `SecretService.get()`.
4. If the service raises an error, `api.errors.translate()` turns it into a status and a Key Vault error code. The vault answers with JSON, or with an HTML error page below `/ui`.

## Key Vault compatibility

The Azure SDK decides what to do from the status and the error code, so keep them exactly as Azure sends them.

The user guide lists the supported operations and the differences from Azure in [Use it as a local Azure Key Vault](../user/azure-key-vault.md). Update that page when you change the API.

- A missing or bad token gets `401` with a `WWW-Authenticate: Bearer authorization="https://<host>/auth", resource="https://vault.azure.net"` header. The SDK reads this header before it asks for a token.
- A name in the deleted state gets `409 Conflict` with the inner code `ObjectIsDeletedButRecoverable`.
- A missing secret gets `404 SecretNotFound`.
- The SDK asks for the latest version with a trailing slash, e.g. `/secrets/name/`. The routes accept both forms, and `redirect_slashes` is off.
- `API_VERSIONS` in `api/routes.py` lists the accepted versions.
- List pages hold at most 25 items and use `nextLink` with `$skiptoken`. Lists never contain values.

### Limits of a secret

The limits are in `storage/secrets.py`.

- A name matches `[0-9a-zA-Z-]{1,127}`.
- A value has at most 25 KiB.
- A version has at most 15 tags.
