<div align="center">

# appkit-vault

  **Local, Azure Key Vault compatible secret store for development**

  ![Version](https://img.shields.io/badge/version-0.4.0-blue)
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
appkit-vault trust   # let your browsers accept the certificate
```

Point any Azure Key Vault client at `https://localhost:8443` and sign in with
the GitHub device flow of the vault.

![Applications and browsers reach the vault on localhost, and it keeps the secrets encrypted on disk](docs/diagrams/overview.svg)

## Documentation

- The [user guide](https://github.com/jenreh/appkit-vault/blob/main/docs/user/index.md) covers setup, containers, the web interface and security.
- The [developer guide](https://github.com/jenreh/appkit-vault/blob/main/docs/developer/index.md) covers how to set up a checkout, the code and the tests.

## Security

See [SECURITY.md](https://github.com/jenreh/appkit-vault/blob/main/SECURITY.md) for the secure defaults and the checklist to go through
before a deployment.

## Branching

See [BRANCHING.md](https://github.com/jenreh/appkit-vault/blob/main/BRANCHING.md) for the repository branch naming policy.
