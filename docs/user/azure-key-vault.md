---
outline: [2, 3]
sources:
  - appkit_vault/api/
  - appkit_vault/auth/routes.py
  - appkit_vault/auth/tokens.py
  - appkit_vault/storage/secrets.py
---

# Use it as a local Azure Key Vault

The vault speaks the secrets part of the Azure Key Vault REST API. Point an Azure SDK or plain HTTP at `https://localhost:8443` instead of `https://<name>.vault.azure.net`, and production code reads local secrets during development.

Every client must handle three differences:

| Topic | Real Key Vault | Local vault |
|---|---|---|
| Sign in | Microsoft Entra ID, `DefaultAzureCredential`, `az login` | GitHub, then a token issued by the vault |
| Challenge check | Resource matches the host | Resource is `https://vault.azure.net`, so turn the SDK check off |
| Certificate | Public CA | Pass `~/.config/appkit/vault-certs/ca.pem`, or [trust the CA](index.md#trust-the-certificate) |

## Get an access token

### With appkit-commons

In Python, `appkit-commons[azure,cli]` handles all three. Sign in once with `appkit-secrets login`, then:

```python
from appkit_commons.configuration.secret_backends.appkit_vault import (
    create_appkit_vault_client,
)

client = create_appkit_vault_client("https://localhost:8443")
print(client.get_secret("db-password").value)
```

It returns a normal `SecretClient` that reads the CA from `APPKIT_VAULT_CA_BUNDLE`, skips the challenge check and renews the token. See [Use the vault](use.md).

### With the device flow

Any other client uses the GitHub device flow of the vault.

> [!NOTE]
> On Windows, run `curl.exe` in PowerShell, put each command on one line, and write the CA path as `"$HOME\.config\appkit\vault-certs\ca.pem"`.

1. Start a sign in. The answer holds `device_code`, `user_code`, `verification_uri` and `interval`.

   ```bash
   curl --cacert ~/.config/appkit/vault-certs/ca.pem \
     -d idp=github https://localhost:8443/auth/device
   ```

2. Open `verification_uri` and enter `user_code` on GitHub.

3. Ask for the token every `interval` seconds while the answer is `authorization_pending`. The final answer holds `access_token`, `refresh_token` and `expires_in`.

   ```bash
   curl --cacert ~/.config/appkit/vault-certs/ca.pem \
     -d grant_type=urn:ietf:params:oauth:grant-type:device_code \
     -d device_code=<device_code> https://localhost:8443/auth/token
   ```

| Token | Lasts | Notes |
|---|---|---|
| Access token | 1 hour | Send as `Authorization: Bearer`. |
| Refresh token | 30 days | Works once and returns a new one. Reusing an old one ends the whole login. |

Renew the access token:

```bash
curl --cacert ~/.config/appkit/vault-certs/ca.pem \
  -d grant_type=refresh_token -d refresh_token=<refresh_token> \
  https://localhost:8443/auth/token
```

End the login:

```bash
curl --cacert ~/.config/appkit/vault-certs/ca.pem \
  -d token=<refresh_token> https://localhost:8443/auth/revoke
```

`GET /auth/whoami` with the access token shows who is signed in.

## Use the Azure SDKs

Each SDK needs a credential that returns the vault's access token, and the challenge check turned off.

### Python

```python
import os
import time

from azure.core.credentials import AccessToken
from azure.keyvault.secrets import SecretClient


class VaultToken:
    """Returns an access token of the local vault."""

    def __init__(self, token: str, expires_on: int) -> None:
        self._token = AccessToken(token, expires_on)

    def get_token(self, *scopes: str, **kwargs: object) -> AccessToken:
        return self._token


client = SecretClient(
    "https://localhost:8443",
    VaultToken(os.environ["VAULT_TOKEN"], expires_on=int(time.time()) + 3600),
    verify_challenge_resource=False,
    connection_verify=os.path.expanduser("~/.config/appkit/vault-certs/ca.pem"),
)
client.set_secret("db-password", "s3cret")
print(client.get_secret("db-password").value)
```

This token expires after one hour. Long running programs should renew it, or use `appkit-commons`.

### .NET

```csharp
var options = new SecretClientOptions
{
    DisableChallengeResourceVerification = true,
};
var client = new SecretClient(new Uri("https://localhost:8443"), credential, options);
```

`credential` is your own `TokenCredential`. .NET uses the system certificate store, so [trust the CA](index.md#trust-the-certificate) first.

### JavaScript and TypeScript

```typescript
const client = new SecretClient("https://localhost:8443", credential, {
  disableChallengeResourceVerification: true,
});
```

`credential` is your own `TokenCredential`. Give Node.js the CA:

```bash
export NODE_EXTRA_CA_CERTS=~/.config/appkit/vault-certs/ca.pem
```

## Call the REST API directly

Every request needs the access token and an `api-version` query parameter.

```bash
TOKEN=<access_token>
CA=~/.config/appkit/vault-certs/ca.pem
```

Set a secret:

```bash
curl --cacert $CA -X PUT -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"value": "s3cret"}' \
  "https://localhost:8443/secrets/db-password?api-version=7.5"
```

Read the latest version:

```bash
curl --cacert $CA -H "Authorization: Bearer $TOKEN" \
  "https://localhost:8443/secrets/db-password?api-version=7.5"
```

Without a valid token the vault answers `401` with a `WWW-Authenticate` header, like a real Key Vault.

## Supported operations

| Operation | Request |
|---|---|
| Set a secret (adds a version) | `PUT /secrets/{name}` |
| Get the latest or one version | `GET /secrets/{name}`, `GET /secrets/{name}/{version}` |
| Update a version's properties | `PATCH /secrets/{name}/{version}` |
| List secrets | `GET /secrets` |
| List versions | `GET /secrets/{name}/versions` |
| Delete a secret | `DELETE /secrets/{name}` |
| List deleted secrets | `GET /deletedsecrets` |
| Get a deleted secret | `GET /deletedsecrets/{name}` |
| Recover a deleted secret | `POST /deletedsecrets/{name}/recover` |
| Purge a deleted secret | `DELETE /deletedsecrets/{name}` |

API versions: `7.4`, `7.5`, `7.6`, `2025-07-01`, `2026-04-01`.

## Differences from Azure Key Vault

Missing:

- Keys and certificates. Only secrets exist.
- Backup and restore.
- Access policies and roles. Every allowed account can read and write every secret, see [Who may sign in](settings.md#who-may-sign-in).
- The management plane (Azure Resource Manager).
- The Azure CLI. `az keyvault` only accepts names below `vault.azure.net`.

Different:

| Topic | Local vault |
|---|---|
| Deleted secrets | Recoverable until you purge them. `recoverableDays` says 90, but nothing is purged automatically. Delete and recover finish at once, so SDK pollers return at once. |
| Lists | At most 25 items per page. `maxresults` must be 1 to 25. |
| Names | Match `[0-9a-zA-Z-]{1,127}`, compared without case. |
| Values and tags | A value has at most 25 KiB. A version has at most 15 tags, each name or value at most 512 characters. |
| Vaults | The server is one vault. Separate projects with a name prefix, e.g. `SECRET_NAMESPACE` in `appkit-commons`. |
| Throttling | None. The vault never answers `429`. |
