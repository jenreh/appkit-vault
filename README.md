<div align="center">

# appkit-vault

  **Local, Azure Key Vault compatible secret store for development**

  ![Version](https://img.shields.io/badge/version-0.1.1-blue)
  [![License: MIT](https://img.shields.io/badge/license-MIT-green)](https://github.com/jenreh/appkit-vault/blob/main/LICENSE.md)
  [![Python](https://img.shields.io/badge/python-3.14%2B-orange)](https://www.python.org)

  [Quick start](#quick-start) • [User guide](https://github.com/jenreh/appkit-vault/blob/main/docs/user/index.md) • [Developer guide](https://github.com/jenreh/appkit-vault/blob/main/docs/developer/index.md) • [Branching](#branching)

</div>

---

## Quick start

```sh
uv tool install appkit-vault
mkdir -p ~/.config/appkit-vault
echo "VAULT_GITHUB_CLIENT_ID=<client id of a GitHub OAuth app with Device Flow>" >> ~/.config/appkit-vault/vault.env
appkit-vault agent install
```

Point any Azure Key Vault client at `https://localhost:8443` and sign in with
`appkit-secrets login` from `appkit-commons[azure,cli]`. The
[user guide](https://github.com/jenreh/appkit-vault/blob/main/docs/user/index.md) covers setup, container access, the web
interface and the threat model. The [developer guide](https://github.com/jenreh/appkit-vault/blob/main/docs/developer/index.md)
explains the code and the tests.

## Project Initialization

Before initializing the project, install these required tools:

1. `uv`: [installation instructions](https://docs.astral.sh/uv/getting-started/installation/)
2. `task`: [installation instructions](https://taskfile.dev/installation/)

After both tools are installed, run:

```sh
task init
```

This installs the required Python version, syncs dependencies, and installs the pre-commit hooks.

## Security

See [SECURITY.md](https://github.com/jenreh/appkit-vault/blob/main/SECURITY.md) for the secure defaults and the checklist to go through
before a deployment.

## Branching

See [BRANCHING.md](https://github.com/jenreh/appkit-vault/blob/main/BRANCHING.md) for the repository branch naming policy.
