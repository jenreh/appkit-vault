> **Superseded in part (2026-12-13).** The vault moved to this repository, runs natively on the host, signs in with the GitHub device flow only and no longer seeds itself. The user guide (`docs/user/`) and the developer guide (`docs/developer/`) describe the current state.

# Spec: `appkit-vault`, a local Azure Key Vault–compatible secret store

## Context

appkit keeps its development secrets (DB credentials, OAuth client secrets, ~25 API keys such as `mn-openai-api-key`) in a plain `.env` file. In production the same names are read from Azure Key Vault via `SECRET_PROVIDER=azure`. The goal is a local secret store that runs as a docker compose service next to the devcontainer, speaks the Azure Key Vault secrets REST API, keeps its data encrypted on a named volume, and is managed with the existing `appkit-secrets` CLI. Then appkit moves its secrets out of `.env` into that store, so dev and prod use the same code path (`SECRET_PROVIDER=azure`).

The design takes ideas from two existing emulators but is built in-house:
- **Lowkey Vault** (nagyesta/lowkey-vault): the vault issues its own tokens; clients must set `verify_challenge_resource=False`.
- **james-gould/azure-keyvault-emulator**: SQLite persistence on a mounted volume, self-signed TLS certs.

Access works like `az login`: the developer signs in once with GitHub or Microsoft (device code or browser), the CLI caches the vault token, and both the CLI and the running app use that cached login.

The vault must also run **standalone, outside any devcontainer** (plain `docker compose` file or `appkit-vault serve` on the host), but it is **always local only**: it must never be reachable from other machines or the internet.

## What already exists (reuse, do not duplicate)

All in `components/appkit-commons/src/appkit_commons/`:
- `configuration/secret_provider.py`: `get_secret()` dispatches on `SecretProvider` (`azure`, `aws_ssm`, `macos`, `windows`, `local`=env). `secret:<name>` values in YAML are resolved through it.
- `configuration/secret_backends/azure.py`: `create_azure_client()` builds `SecretClient(vault_url=AZURE_KEY_VAULT_URL, credential=DefaultAzureCredential())`; `azure_secret_name()` maps namespace + name; `AzureKeyVaultBackend.get()` (read only).
- `configuration/secret_backends/base.py`: `SecretBackend` (get) and writable `SecretStore` protocol (`exists`, `set`, `delete`, `list_names`).
- `configuration/secret_backends/settings.py`: `SECRET_PROVIDER`, `SECRET_NAMESPACE` handling.
- `cli/secrets_app.py` (387 lines): typer app `appkit-secrets` with `add`, `update`, `delete`, `list`, `env`, `check`, `completion`. `resolve_provider()` currently rejects everything except `macos`/`windows`.
- `cli/secret_check.py`: `required_secret_names()` finds every `secret:` reference in `configuration/config*.yaml`.
- Tests: `components/appkit-commons/tests/test_cli_secrets*.py`, `test_secret_*.py`.
- Optional extras in `components/appkit-commons/pyproject.toml`: `azure`, `aws`, `cli`.

Devcontainer: `.devcontainer/docker-compose.yml` (services `app`, `db`; volumes `appkit-dev-state`, `appkit-postgres-data`), `.devcontainer/devcontainer.json`, `.devcontainer/post-create.sh` (runs `task init`). Task runner: `Taskfile.dist.yml`. `.env.default` is the committed template; `.env` is loaded with `override=True` (so `.env` values beat compose env).

## Requirements

### A. New package `components/appkit-vault` (module `appkit_vault`)

1. FastAPI service, Python 3.14, SQLAlchemy 2.0 on SQLite, Pydantic models, `cryptography` for AES-GCM. Added to the uv workspace and published like the other `components/*` packages. Console script `appkit-vault` with `serve`, `rotate-key`, `healthcheck`.
2. **Key Vault secrets API subset**, api-version 7.4 and 7.5 accepted (`?api-version=` required, 400 otherwise), JSON shapes and error envelope (`{"error": {"code", "message"}}`) as in the official REST reference:
   - `PUT /secrets/{name}` set (value, contentType, attributes `enabled/nbf/exp`, tags) → new version
   - `GET /secrets/{name}` and `GET /secrets/{name}/{version}`
   - `PATCH /secrets/{name}/{version}` update properties
   - `GET /secrets` and `GET /secrets/{name}/versions` with `maxresults` and `nextLink` paging; list items never contain values
   - `DELETE /secrets/{name}` (soft delete) and `GET /deletedsecrets`, `GET /deletedsecrets/{name}`, `DELETE /deletedsecrets/{name}` (purge), `POST /deletedsecrets/{name}/recover`
   - Name rule as Key Vault: `^[0-9a-zA-Z-]{1,127}$`; ids look like `https://<host>/secrets/<name>/<32-hex-version>`.
   - `SecretNotFound` / `Conflict` (name exists in deleted state) codes exactly as Azure returns them, since the SDK maps on them.
3. **`az login`-style SSO with GitHub or Microsoft:** the developer logs in once; the vault then trusts tokens it issued.
   - **Device code flow (default, works headless in the container):** `POST /auth/device` (body: `idp=github|microsoft`) makes the vault start the upstream device flow (GitHub `https://github.com/login/device/code`, Microsoft Entra `/{tenant}/oauth2/v2.0/devicecode`) and returns `user_code`, `verification_uri`, `device_code`, `interval`. The CLI prints them (and opens the browser when it can); `POST /auth/token` (`grant_type=urn:ietf:params:oauth:grant-type:device_code`) is polled by the CLI while the vault polls the provider. Only public client IDs are needed, no client secrets.
   - **Browser flow (`--web`):** authorization code + PKCE with redirect to `https://localhost:8443/auth/callback` (forwarded port). Microsoft uses a public client (no secret, see `AzureOAuthConfig.is_public_client` idea in `appkit_user/configuration.py`). GitHub's web flow needs a client secret, so it is only enabled when `VAULT_GITHUB_CLIENT_SECRET` is provided via a gitignored `.devcontainer/.env.vault`; otherwise `--web --github` fails with a clear message pointing to device flow.
   - **Identity → allowlist:** after the provider login the vault reads the identity (GitHub `/user` login + verified primary email; Microsoft `id_token` claims `oid`, `tid`, `preferred_username`) and checks `VAULT_ALLOWED_PRINCIPALS` (comma list: `github:<login>`, `github-org:<org>` (needs `read:org`), `microsoft:<email>`, `microsoft-tenant:<tid>`). If the list is empty, the first successful login becomes the owner (stored in the DB, logged at info); later logins must match it. Denied logins → 403 with a clear message.
   - **Vault tokens:** access token = JWT (HS256) signed with a signing key kept in the keys volume, 1 h lifetime, `aud=https://vault.azure.net`, `sub=<idp>:<id>`; refresh token = random, 30 days, rotated on use, stored only as a hash. `POST /auth/token` with `grant_type=refresh_token` refreshes, `POST /auth/revoke` logs out. Upstream provider tokens are discarded right after the identity check.
   - **Key Vault challenge:** unauthenticated data-plane calls get `401` with `WWW-Authenticate: Bearer authorization="https://<vault-host>/auth", resource="https://vault.azure.net"`, as the SDK expects. Invalid, expired or revoked tokens → 401.
   - Reuse ideas (PKCE pair, UPN→email, provider URLs) from `appkit_user/authentication/backend/services/oauth_service.py` and `appkit_user/configuration.py`, but **do not depend on appkit-user** (it pulls in Reflex and the user DB); implement a small `httpx`-based client in the vault. Use Context7 for current GitHub device flow and Entra device code docs.
   - Vault env for the OAuth apps (non-secret): `VAULT_GITHUB_CLIENT_ID` (OAuth app with device flow enabled), `VAULT_MICROSOFT_CLIENT_ID`, `VAULT_MICROSOFT_TENANT` (default `organizations`). At least one IdP must be configured or the vault refuses to start.
4. **TLS:** data plane only over HTTPS (the Azure SDK refuses bearer tokens over HTTP). On first start the vault creates a self-signed CA + server cert (SANs `vault`, `localhost`, `127.0.0.1`) and writes `ca.pem` to `~/.appkit/vault-certs/` on the host, a folder that consumers mount.
5. **Encryption at rest, passphrase handled automatically (user never sees it):**
   - Envelope encryption: one random 256-bit data key (DEK) encrypts every secret value (AES-GCM, unique nonce per version, AAD = name+version). The DEK is stored wrapped by a key-encryption key derived from a passphrase (scrypt, random salt).
   - First start: the DEK is wrapped with `VAULT_INITIAL_PASSPHRASE` (compose env). Immediately afterwards the vault generates a random passphrase (`secrets.token_urlsafe(48)`), re-wraps the DEK with it, writes it to the **key volume** (file mode 0400, owned by the vault user) and never uses the initial passphrase again. Later starts read the generated passphrase from the key volume automatically.
   - If the store was wrapped with the initial passphrase but no generated passphrase exists yet (e.g. interrupted first start), unwrap with the initial one and rotate. Rotation is idempotent and atomic (write temp file, fsync, rename).
   - `appkit-vault rotate-key` re-wraps the DEK with a new generated passphrase (no re-encryption of values).
   - The passphrase and DEK are never logged, never returned by any endpoint, never in env after startup.
   - Threat model to document: data volume alone (backup, copy, `docker volume export`) is useless; someone with access to both volumes or root on the Docker host can decrypt. Dev-only service.
6. Volumes: `appkit-vault-data` (SQLite: secrets, owner, refresh-token hashes), `appkit-vault-keys` (generated passphrase, JWT signing key, TLS private key; mounted only into the vault container). The public `ca.pem` goes to the host folder `~/.appkit/vault-certs/`, mounted read-only into consumers. It is a folder because Apple Container (socktainer) attaches a named volume to one running container only.
7. **Web interface (Key Vault portal style), served by the same FastAPI app on `https://localhost:8443/ui`:**
   - Server-rendered with Jinja2 + htmx and one small CSS file shipped in the package (no Node build, no CDN; vendor `htmx.min.js` as a static file). Light/dark via `prefers-color-scheme`.
   - Login page with "Sign in with GitHub" / "Sign in with Microsoft" buttons using the browser flow from A3 (same allowlist). Session = HttpOnly, Secure, SameSite=Strict cookie holding a server-side session id (stored hashed, 8 h idle timeout); logout button. CSRF token on every form/htmx POST. When the browser flow is not available for an IdP (GitHub without client secret), the page shows the device-code flow instead (code + link, page polls).
   - **Secrets list:** table like the portal blade — name, status (enabled/disabled), content type, expiry, last updated; search by name; sort by name/updated; paging. Values are never in the list.
   - **Secret detail:** versions table (version id, created, enabled, nbf/exp); per version a masked value with "Show" (fetched on click via htmx, hidden again after 30 s or on navigation) and "Copy" (copies without rendering the value into the DOM longer than needed).
   - **Actions:** "+ Generate/Import" (name, value as password field, content type, activation/expiry date, enabled, tags), "New version" on an existing secret, edit properties of a version (enabled, dates, content type, tags), delete (soft delete with confirm dialog). A **"Manage deleted secrets"** view lists soft-deleted secrets with recover and purge (purge needs typing the name to confirm).
   - The UI uses the same storage/service layer as the REST API (no HTTP self-calls), so validation rules are identical. Name validation and errors show inline.
   - Security headers: strict CSP (`default-src 'self'`, no inline script), `X-Frame-Options: DENY`, `Cache-Control: no-store` on every page that can show a value. Value reveals are logged at debug with the name only, never the value.
8. `GET /healthz` (no auth, no data) for the compose healthcheck. Logging per house rules: `logger.debug` default, no f-strings in logger calls, never log names together with values.
9. Multi-stage Dockerfile (use the `docker-multi-stage` skill): non-root user, healthcheck, only runtime deps in the final stage.
10. **Standalone, local-only operation:**
    - Three ways to run, same code: (a) as a service in the appkit devcontainer compose (section C), (b) standalone with `components/appkit-vault/docker-compose.yml` (vault service + its two volumes and `~/.appkit/vault-certs/`, nothing else; `docker compose -f components/appkit-vault/docker-compose.yml up -d`), (c) without Docker via `appkit-vault serve --data-dir ~/.appkit/vault-server` (uvx/pip install), keys and certs in subfolders with 0700/0600 permissions.
    - The standalone compose file publishes only `127.0.0.1:8443:8443` (never `0.0.0.0`). `appkit-vault serve` binds to `127.0.0.1` by default; any non-loopback `--host` is refused unless the process runs inside a container (detected via `/.dockerenv` or `VAULT_IN_CONTAINER=1`, set in the Dockerfile), where binding `0.0.0.0` is needed for the published loopback port and the compose network.
    - Request guard middleware (defense in depth): reject requests whose `Host` header is not one of `localhost`, `127.0.0.1`, `[::1]`, `vault`, or names in `VAULT_ALLOWED_HOSTS`, and requests whose client IP is not loopback or a private/link-local address (RFC 1918, RFC 4193, Docker bridge ranges) → 403. This also blocks DNS-rebinding against the UI. Log the refusal at warning without headers.
    - OAuth redirect URI is always `https://localhost:8443/auth/callback`; no config option for public hostnames, no reverse-proxy/`X-Forwarded-*` support.
    - Clients (CLI, `AppkitVaultCredential`) refuse an `AZURE_KEY_VAULT_URL` whose host is not a Key Vault cloud domain and not loopback/`vault`/`VAULT_ALLOWED_HOSTS`, so a token is never sent to a remote non-Azure host.
    - Other projects use it the same way: point `AZURE_KEY_VAULT_URL` at `https://localhost:8443`, `AZURE_KEY_VAULT_CA_BUNDLE` at the exported CA, `appkit-secrets login`. A `SECRET_NAMESPACE` per project keeps several projects apart in one vault.

### B. `appkit-commons` changes

1. `create_azure_client()`: when the vault host is **not** a public Azure Key Vault domain (`*.vault.azure.net`, `*.vault.azure.cn`, `*.vault.usgovcloudapi.net`, `*.vault.microsoftazure.de`) it uses `AppkitVaultCredential` instead of `DefaultAzureCredential` and passes `verify_challenge_resource=False`; optional `AZURE_KEY_VAULT_CA_BUNDLE` → `connection_verify=<path>`. Real Azure behaviour stays unchanged.
2. New `AppkitVaultCredential` (azure-core `TokenCredential`, sync; async variant only if a caller needs it) in `configuration/secret_backends/appkit_vault.py`: reads the cached login for the vault URL, refreshes it via `POST /auth/token` when it expires in < 5 min, writes the rotated refresh token back, and raises `ClientAuthenticationError` with "run `appkit-secrets login`" when there is no valid login. Must not log tokens.
3. Token cache (like `~/.azure`): `$APPKIT_VAULT_CONFIG_DIR` or `~/.appkit/vault/credentials.json`, keyed by vault URL, file mode 0600, atomic writes. In the devcontainer set `APPKIT_VAULT_CONFIG_DIR=/home/vscode/.persist/appkit-vault` so the login survives container rebuilds (the `dev-state` volume).
4. New `AzureKeyVaultStore` implementing `SecretStore` (`exists`, `set`, `delete`, `list_names`) on top of `SecretClient`, respecting `azure_secret_name()` namespace prefixing (list strips the prefix and only returns names in the namespace). `delete` = soft delete + wait; `--purge` option purges.
5. `appkit-secrets` CLI:
   - New `login` command (`--github` | `--microsoft`, default: the only configured IdP or a prompt; `--web` for the browser flow, default device code; `--vault-url`, default `AZURE_KEY_VAULT_URL`). Prints the user code and verification URL, tries to open the browser, polls, stores the tokens in the cache, prints "Logged in as github:<login>". New `logout` (revokes the refresh token, deletes the cache entry) and `whoami`.
   - All commands that talk to the local vault fail with "not logged in, run `appkit-secrets login`" instead of a stack trace.
   - `resolve_provider()` also accepts `azure` (explicit `--provider azure` or `SECRET_PROVIDER=azure`); help text updated. Works against the local vault and a real Azure Key Vault alike.
   - `list` prints a table: name, masked value, updated date. Masking: `••••••••` for values < 12 chars, otherwise `••••••••` + last 4 chars; `--names-only` keeps today's output. No command prints full values except the existing `env`.
   - New `import-env` command: reads a dotenv file (default `.env`), imports keys that are referenced by `secret:` in the configuration (via `required_secret_names(..., all_profiles=True)`) or passed with `--include`; skips existing secrets unless `--overwrite`; `--dry-run`; prints a masked summary. `--prune` writes `.env.bak` and removes the imported lines from `.env`.
   - `check` works for `azure` too.
6. Keep `cli/secrets_app.py` ≤ 1000 lines; split commands into modules if needed.

### C. Migrate appkit (reference project)

1. `.devcontainer/docker-compose.yml`: add `vault` service (built from `components/appkit-vault`), port bound to `127.0.0.1:8443` only, healthcheck, the two volumes and `~/.appkit/vault-certs/`; `app` service `depends_on: vault (service_healthy)`, mounts `~/.appkit/vault-certs/` read-only at `/vault-certs` and sets `SECRET_PROVIDER=azure`, `AZURE_KEY_VAULT_URL=https://vault:8443`, `AZURE_KEY_VAULT_CA_BUNDLE=/vault-certs/ca.pem`, `APPKIT_VAULT_CONFIG_DIR=/home/vscode/.persist/appkit-vault`. The `vault` service reads `VAULT_GITHUB_CLIENT_ID`, `VAULT_MICROSOFT_CLIENT_ID`, `VAULT_MICROSOFT_TENANT`, `VAULT_ALLOWED_PRINCIPALS` and `VAULT_INITIAL_PASSPHRASE` from compose env with an optional gitignored `.devcontainer/.env.vault` (`env_file` with `required: false`). Forward port 8443 in `devcontainer.json` so the browser login callback reaches the vault.
   - `post-create.sh` prints a one-line hint: "run `appkit-secrets login` to unlock the secret store" when no cached login exists. It must not start an interactive login itself.
2. `.env.default`: drop all `mn-*` secret entries and `SECRET_PROVIDER`; document the vault variables instead. Because `.env` overrides compose env, the migration notes must tell the user to remove `SECRET_PROVIDER` from their own `.env` (or `import-env --prune` does it).
3. Taskfile tasks: `vault:up`, `vault:ca` (show `~/.appkit/vault-certs/ca.pem` for macOS host use), `secrets:import` (runs `appkit-secrets import-env --provider azure`).
4. macOS host dev (`.venv.mac`, see memory `appkit-dual-venv-setup`): document the host env values (`AZURE_KEY_VAULT_URL=https://localhost:8443`, CA bundle at `~/.appkit/vault-certs/ca.pem`) so `reflex run` on the host also reads from the vault. On the host the login cache is `~/.appkit/vault/`, so the user runs `appkit-secrets login` once on the host as well.
5. Docs page under `docs/` (use the `python-documentation` skill): setup, CLI usage, migration from `.env`, threat model, how to reset (delete volumes).

## Deliverables

- `components/appkit-vault/` (pyproject, `src/appkit_vault/` with `api/` (Key Vault REST), `auth/` (device + browser flow, tokens, sessions), `ui/` (routes, `templates/`, `static/`), `storage/`, `crypto/`, TLS bootstrap, CLI; Dockerfile, README, tests). Every file ≤ 1000 lines.
- Changes in `components/appkit-commons/src/appkit_commons/configuration/secret_backends/azure.py` and `cli/` + tests
- `.devcontainer/docker-compose.yml`, `.env.default`, `Taskfile.dist.yml`, `.gitignore`, docs page

## Tests (write first)

- **SDK contract tests:** run the real `azure-keyvault-secrets` `SecretClient` against the FastAPI app in-process via a custom azure-core `HttpTransport` that wraps `TestClient` (no network): set/get/list (paging with small `maxresults`)/versions/update properties/delete/recover/purge, not-found and conflict mapping, challenge + token flow.
- Crypto unit tests: round trip, wrong passphrase fails, tampered ciphertext/AAD fails, first-start rotation away from the initial passphrase, interrupted rotation recovery, `rotate-key` keeps values readable, the data volume file contains no plaintext value.
- Auth tests with the upstream IdPs mocked (`respx` or an httpx `MockTransport`): GitHub and Microsoft device flow (pending → slow_down → success, expired code, denied), browser flow with PKCE and `state` check, allowlist match/deny per principal kind, first-login owner bootstrap, refresh-token rotation (old refresh token rejected after use), revoke, expired/foreign/tampered JWT → 401.
- `AppkitVaultCredential`: uses cached token, refreshes near expiry and persists the rotated refresh token, missing login → `ClientAuthenticationError` with the login hint, cache file mode 0600.
- CLI `login`/`logout`/`whoami` with a mocked vault.
- Local-only guard: foreign `Host` header → 403, public client IP → 403, loopback/private IP → allowed; `serve --host 0.0.0.0` outside a container refused; client refuses a remote non-Azure vault URL.
- Web UI with `TestClient`: unauthenticated → redirect to login; list/search/paging render without values; show-value endpoint requires session + CSRF and sets `no-store`; create, new version, edit properties, delete, recover, purge (with name confirmation); CSRF missing/wrong → 403; CSP header present.
- appkit-commons: `AzureKeyVaultStore` with a mocked client, `verify_challenge_resource` decision per host, CLI `list` masking, `import-env` (dry run, overwrite, prune, `.env.bak`).
- Coverage ≥ 80% for new non-Reflex code. Run component tests with `pytest -c pyproject.toml components/<pkg>/tests` (memory `pytest-component-path-picks-component-config`).

## Success criteria

1. `task test`, `task lint`, `task format` (only changed `.py` files) pass.
2. Rebuild the devcontainer: `vault` is healthy; `docker volume ls` shows the three vault volumes; the keys volume holds a generated passphrase, and `VAULT_INITIAL_PASSPHRASE` no longer unlocks the store.
3. In the app container, before login: `appkit-secrets list` fails with the login hint. `appkit-secrets login --github` (device code) and `appkit-secrets login --microsoft --web` both succeed for an allowed account; a non-allowed account gets a clear denial; `whoami` shows the principal. After a container rebuild the login is still valid.
4. In the app container: `appkit-secrets import-env --dry-run` lists the expected `mn-*` names; `appkit-secrets import-env --prune` moves them; `appkit-secrets list` shows masked values; `appkit-secrets check --all-profiles` reports nothing missing.
5. `reflex run` starts and logs in with secrets coming from the vault (through the cached login), with no `mn-*` keys left in `.env`. After `appkit-secrets logout` the app fails fast at startup with the login hint.
6. Open `https://localhost:8443/ui` on the host browser (after trusting or accepting the dev CA), sign in with GitHub and with Microsoft, see the imported secrets, reveal one value, add a new secret and a new version, disable and delete one, recover it from "Manage deleted secrets". The CLI `list` shows the same state. Take a screenshot of the list and detail pages for the PR.
7. `docker compose restart vault` → secrets still readable without any user input. Copying only `appkit-vault-data` into a fresh vault with a new key volume → values cannot be decrypted.
8. Standalone: with the devcontainer stopped, `docker compose -f components/appkit-vault/docker-compose.yml up -d` on the host works with the same login and UI; `docker port` shows only `127.0.0.1:8443`; a request from another machine on the LAN (or `curl -H 'Host: evil.example' https://localhost:8443/healthz -k`) is refused. `appkit-vault serve` on the host also works and refuses `--host 0.0.0.0`.
9. Pointing `AZURE_KEY_VAULT_URL` at a real `*.vault.azure.net` still works unchanged (unit test for the host check).

## Out of scope

- Keys and certificates APIs, backup/restore endpoints, RBAC/access policies, management plane (ARM), `az keyvault` CLI compatibility (it requires `*.vault.azure.net` names).
- Production use of `appkit-vault`, any exposure beyond the local machine (no public hostname, reverse proxy, or remote access mode); the root `docker-compose.yml` / `.env.docker` (real Azure Key Vault) stays as is.
- Writable AWS SSM store in the CLI.
- Google/Apple login, per-secret permissions or roles (every allowed principal can read and write everything), non-interactive service principals / CI tokens.
- Creating the GitHub OAuth app and Entra app registration (document the manual steps: GitHub OAuth app with "Enable Device Flow"; Entra app as public client with "Allow public client flows" and redirect `https://localhost:8443/auth/callback`).
