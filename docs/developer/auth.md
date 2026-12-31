---
sources:
  - appkit_vault/auth/
  - appkit_vault/ui/routes.py
  - appkit_vault/ui/passkeys.py
---

# Sign in and tokens

## GitHub device flow

Every account signs in with the GitHub device flow first. In the web interface it can then add [passkeys](#passkeys). API clients and the web interface use the same `LoginService` in `auth/flows.py`.

![The client starts the sign in at the vault, you enter the code on GitHub, and the client asks the vault until it gets its tokens](../diagrams/sign-in.svg)

- The vault keeps flows in memory for at most 15 minutes, and at most 100 at a time. It never calls GitHub while it holds the lock on the flow table.
- The vault drops the GitHub token right after it has read the user.
- A web login binds the flow to the browser with the `__Host-vault_device` cookie, so only the browser that started a flow can finish it.

## Passkeys

`Passkeys` in `auth/passkeys.py` adds and checks passkeys (WebAuthn) with the `fido2` package. `ui/passkeys.py` holds the routes, and `ui/static/passkeys.js` calls the browser.

- Only a signed in user can add a passkey. The row in the `passkeys` table keeps the identity of that user, and a sign in with the passkey starts a web session for it. The vault does not call GitHub then, but `AccessPolicy.is_allowed()` still decides.
- The passkey has to be discoverable, so nobody types a user name, and the device has to verify the user.
- A challenge lives in memory for 5 minutes, at most 100 at a time, and works once. The `__Host-vault_passkey` cookie binds it to the browser that asked for it. A challenge for a new passkey is also bound to the account.
- The origin has to match exactly, including the port. The default check of `fido2` would accept other ports and subdomains.
- The relying party ID is the name in the `Host` header, which `LocalOnlyGuard` has already checked. WebAuthn does not allow IP addresses.
- If a device counts its signatures, the counter has to grow. If it does not, there may be a copy of the passkey, and the vault refuses it. Synced passkeys always send 0.

## Who may sign in

`AccessPolicy` in `auth/identity.py` decides who may sign in. The [settings page](../user/settings.md#who-may-sign-in) of the user guide explains the rules. The policy stores the owner and each pinned account with `claim_meta()`, which writes a value only once.

## Access and refresh tokens

`TokenService` in `auth/tokens.py` issues the tokens of the vault.

- The access token is a JWT signed with HS256 and the key in `keys/jwt.key`. It lasts one hour. Its audience is `https://vault.azure.net` and its `sid` claim points to a row in the `logins` table.
- The refresh token is random and lasts 30 days. The vault stores only its SHA-256 hash.
- `verify()` checks the login row and the access policy on every request. So a revoked login or an account removed from the list stops working at once.

A refresh token works once and then gives a new one. If someone uses an old refresh token again, a copy of it is in use somewhere, so the vault ends the whole login.

![Each refresh replaces the token. Sending a used token again ends the login](../diagrams/token-rotation.svg)

## Web sessions

The web interface uses the sessions in `auth/sessions.py` instead of tokens.

- The cookie `__Host-vault_session` holds a random id.
- The database holds the hash of the id and the CSRF token.
- A session ends after 8 hours without use.
