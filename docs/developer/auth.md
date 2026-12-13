---
sources:
  - appkit_vault/auth/
  - appkit_vault/ui/routes.py
---

# Sign in and tokens

## GitHub device flow

The vault supports only the GitHub device flow. The CLI and the web interface use the same `LoginService` in `auth/flows.py`.

```mermaid
sequenceDiagram
  actor Dev as Developer
  participant CLI as appkit-secrets
  participant Vault
  participant GitHub
  CLI->>Vault: POST /auth/device
  Vault->>GitHub: start device flow
  GitHub-->>Vault: device code, user code
  Vault-->>CLI: flow id, user code, link
  Dev->>GitHub: enter user code
  loop until done
    CLI->>Vault: POST /auth/token (device grant)
    Vault->>GitHub: poll
  end
  GitHub-->>Vault: GitHub token
  Vault->>GitHub: read user
  Vault->>Vault: AccessPolicy.admit(identity)
  Vault-->>CLI: access token, refresh token
```

- The vault keeps flows in memory for at most 15 minutes, and at most 100 at a time. It never calls GitHub while it holds the lock on the flow table.
- The vault drops the GitHub token right after it has read the user.
- A web login binds the flow to the browser with the `__Host-vault_device` cookie, so only the browser that started a flow can finish it.

## Who may sign in

`AccessPolicy` in `auth/identity.py` decides who may sign in. The [settings page](../user/settings.md#who-may-sign-in) of the user guide explains the rules. The policy stores the owner and each pinned account with `claim_meta()`, which writes a value only once.

## Access and refresh tokens

`TokenService` in `auth/tokens.py` issues the tokens of the vault.

- The access token is a JWT signed with HS256 and the key in `keys/jwt.key`. It lasts one hour. Its audience is `https://vault.azure.net` and its `sid` claim points to a row in the `logins` table.
- The refresh token is random and lasts 30 days. The vault stores only its SHA-256 hash.
- A refresh token works once and then gives a new one. If someone uses an old refresh token again, the vault ends the whole login, because a copy of the token is in use somewhere.
- `verify()` checks the login row and the access policy on every request. So a revoked login or an account removed from the list stops working at once.

## Web sessions

Web sessions in `auth/sessions.py` work the same way.

- The cookie `__Host-vault_session` holds a random id.
- The database holds the hash of the id and the CSRF token.
- A session ends after 8 hours without use.
