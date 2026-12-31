---
sources:
  - tests/
  - appkit_vault/api/
---

# Testing and conventions

## Tests

Tests are in `tests/`. Write the test first, then the code.

- `tests/vault_testkit.py` has the helpers. `FakeClock` controls time. `FakeIdp` answers the GitHub calls through an `httpx2.MockTransport`. `PasskeyDevice` signs like a real passkey. `Vault` builds an app in a temporary folder and gives you a `TestClient` and a login.
- `tests/conftest.py` turns off `vault.env` and sets `VAULT_PASSPHRASE_STORE=file`, so tests never read your settings or touch your keychain.
- `tests/test_vault_sdk_contract.py` runs the real `azure-keyvault-secrets` `SecretClient` against the app in the same process, through a custom transport. Add a case there when you change anything the SDK sees.
- The `vault` fixture gives each test a fresh vault.
- The `each_store` fixture runs a test on SQLite and on PostgreSQL. Set `TEST_POSTGRES_URL` to a server where the tests may create databases, or the PostgreSQL half is skipped. CI on Linux always has one.

CI runs the tests on Linux and on Windows. On Windows the agent runs as a scheduled task and files lock differently, so a change in `agent/` or `files.py` needs tests that pass on both. Tests for one system fake the system calls, e.g. `ScheduledTask` takes a `run` callable instead of calling `schtasks`.

Run one file while you work:

```bash
uv run pytest tests/test_vault_secrets.py
```

## Add an API operation

1. Write a contract test in `tests/test_vault_sdk_contract.py` that calls the SDK method.
2. Add the logic to `SecretService` and raise a `SecretError` subclass for each failure.
3. Add the route to `api/routes.py` and the JSON shape to `api/schemas.py`.
4. If a new error needs its own Key Vault code, add it to `translate()` in `api/errors.py`.
5. If the web interface should offer it, add a route in `ui/routes.py` that calls the same service method.

## Logging

- Use `logger.debug` by default, `logger.info` for important events, and `warning` or `error` only for problems.
- Pass values as arguments, e.g. `logger.info("Login of %s", principal)`, and never use f-strings in logger calls.

> [!WARNING]
> Never log a secret value, a passphrase, a token or a request header. `serve` turns the uvicorn access log off, because the query strings of a sign in can hold codes.

## Documentation

The documentation is in `docs/` and pypress renders it. Preview it with:

```bash
uvx --python 3.14 --from "pypress-toolkit>=1.0.2" pypress docs
```

- When you change what a user sees or a setting, update the [user guide](../user/index.md) in the same pull request.
- When you change how the code is built, update the [developer guide](index.md).
- When you add, rename or remove a page, update the nav bar and the sidebar in `docs/pypress.json`.
- The diagrams are plain SVG files in `docs/diagrams/`. Edit them by hand, and check them in light and dark mode.
- Take screenshots only from a vault with demo data, e.g. `.agents/skills/verify/drive.py --keep`. Do not name an image `secrets.png`, because `.gitignore` excludes `secrets.*`.
