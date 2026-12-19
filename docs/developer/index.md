---
sources:
  - Taskfile.dist.yml
  - taskfiles/Taskfile.qa.yml
  - pyproject.toml
---

# Developer guide

For people who change the vault. To install and use it, see the [user guide](../user/index.md).

## Set up a checkout

You need [`uv`](https://docs.astral.sh/uv/getting-started/installation/) and [`task`](https://taskfile.dev/installation/).

```bash
git clone https://github.com/jenreh/appkit-vault.git
cd appkit-vault
task init
```

`task init` installs Python 3.14, the dependencies with the dev group, and the pre-commit hooks.

## Tasks

| Task | What it does |
|---|---|
| `task serve` | Runs the vault from this checkout on `https://localhost:8443`. |
| `task test` | Runs pytest with coverage. Coverage must stay at 80% or more. |
| `task lint` | Runs `task format` and then `task typecheck`. |
| `task format` | Runs `ruff check --fix` and `ruff format`. |
| `task typecheck` | Runs `ty`. |
| `task release:suggest` | Shows the next version and the release notes. See [Release](release.md). |
| `task audit` | Checks the locked dependencies for known vulnerabilities. |
| `task pre-commit` | Runs every pre-commit hook on every file, including `betterleaks`. |
| `task tool:install` | Installs this checkout as the `appkit-vault` command, so changes take effect without a new install. |
| `task trust` | Runs `appkit-vault trust` from this checkout. See [The certificate](../user/run.md#the-certificate). |

> [!NOTE]
> `task serve` uses the same `vault.env` and data as an installed vault, and the same port 8443. Run `appkit-vault agent uninstall` first.

## Dependencies

Add one with `uv add <name>`. The vault calls GitHub with `httpx2`. `httpx` is a dev dependency for the tests only.

## Read next

- [Architecture](architecture.md): modules and the path of a request.
- [Sign in and tokens](auth.md): GitHub login and vault tokens.
- [Encryption and storage](encryption.md): keys and the database.
- [Testing and conventions](testing.md): tests, logging and docs.
- [Release](release.md): cut a release and the one-time PyPI setup.
