---
outline: [2, 3]
sources:
  - appkit_vault/
---

# Architecture

## The package

The code is in `appkit_vault/`. Each module or folder has one concern.

![cli.py starts factory.py, which builds the web application. ui, auth and api use storage, and storage uses crypto](../diagrams/modules.svg)

| Path | Holds |
|---|---|
| `cli.py` | The `appkit-vault` command. `add`, `update`, `delete` and `list` open the store directly and call `SecretService`, so they work without the server. |
| `agent/` | The background service, with one class per system behind the `Service` protocol. `container_dns.py` keeps the DNS redirect of [Apple Container](../user/containers.md#apple-container) alive, and `doctor.py` holds the checks of `appkit-vault doctor`. |
| `trust.py` | `appkit-vault trust`, which adds `ca.pem` to the trust store of the user. |
| `tls.py` | Creates the local CA and the server certificate, and publishes `ca.pem`. |
| `factory.py` | `create_app()`, the only place that builds and connects all parts. `open_keyring()` picks the passphrase store. `open_reader()` is the entry point for applications that use the vault as a library. |
| `context.py` | `Services`, the frozen set of services that every route gets. |
| `guard.py` | `LocalOnlyGuard`, the ASGI middleware in front of every request. It also sets the security headers. |
| `api/` | The Key Vault REST API with `routes.py`, the JSON shapes in `schemas.py`, and the errors in `errors.py`. |
| `auth/` | GitHub sign in, passkeys and the tokens of the vault. See [Sign in and tokens](auth.md). |
| `ui/` | The web interface with routes, Jinja2 templates and static files. It uses htmx and needs no Node build. |
| `storage/` | The database in `database.py`, its SQLite and PostgreSQL backends in `engines.py`, the tables in `models.py`, and `SecretService` in `secrets.py`. |
| `crypto/` | The encryption of values and the passphrase. See [Encryption and storage](encryption.md). |
| `config.py` | `VaultSettings`, read from `VAULT_*` variables and `vault.env`. |
| `hosts.py` | `LOCAL_NAMES`, the host names the vault answers to and signs certificates for. |
| `http.py` | Request helpers, e.g. a body reader with a 64 KiB limit. |
| `files.py` | Private folders, atomic file writes and a file lock between processes. |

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
| File modes | `0700` folders, `0400` key files | Not set, the ACL of the user folder applies | `0700` folders, `0400` key files |
| File lock | `fcntl` | `msvcrt` | `fcntl` |
| `serve --host` other than loopback | Refused | Refused | Allowed only inside a container |

The passphrase also lives in a different place on each system. See [Passphrase stores](encryption.md#passphrase-stores).

## How a request moves through the vault

![The guard refuses foreign requests with 403. Each path then has its own sign in check before it reaches a service](../diagrams/request-path.svg)

1. `LocalOnlyGuard` refuses a request with `403` in three cases. It never reads forwarding headers.
   - The client address is not loopback or private.
   - The `Host` header is not a known name.
   - A write request carries a foreign `Origin` header.
2. FastAPI picks the route by its path, and the route checks the sign in.
3. The route calls a service, e.g. `SecretService.get()`.
4. If the service raises an error, `api.errors.translate()` turns it into a status and a Key Vault error code. The vault answers with JSON, or with an HTML error page below `/ui`.

## Key Vault compatibility

The Azure SDK decides what to do from the status and the error code, so keep them exactly as Azure sends them.

The user guide lists the [supported operations](../user/azure-key-vault.md#supported-operations) and the [limits and the differences from Azure](../user/azure-key-vault.md#differences-from-azure-key-vault). Update that page when you change the API. The limits of a secret are constants in `storage/secrets.py`.

- A missing or bad token gets `401` with a `WWW-Authenticate: Bearer authorization="https://<host>/auth", resource="https://vault.azure.net"` header. The SDK reads this header before it asks for a token.
- A name in the deleted state gets `409 Conflict` with the inner code `ObjectIsDeletedButRecoverable`.
- A missing secret gets `404 SecretNotFound`.
- The SDK asks for the latest version with a trailing slash, e.g. `/secrets/name/`. The routes accept both forms, and `redirect_slashes` is off.
- `API_VERSIONS` in `api/routes.py` lists the accepted versions.
- Lists never contain values. Pages are linked with `nextLink` and `$skiptoken`.
