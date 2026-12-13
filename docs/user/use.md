---
sources:
  - appkit_vault/ui/
  - appkit_vault/api/
---

# Use the vault

Applications and the `appkit-secrets` command use the Key Vault API. People use the web interface.

## From an application

`appkit-commons[azure,cli]` has the client and the `appkit-secrets` command.

```bash
export SECRET_PROVIDER=appkit_vault
export APPKIT_VAULT_CA_BUNDLE="$HOME/.config/appkit/vault-certs/ca.pem"
# APPKIT_VAULT_URL defaults to https://localhost:8443
appkit-secrets login
appkit-secrets list
```

On Windows:

```powershell
$env:SECRET_PROVIDER = "appkit_vault"
$env:APPKIT_VAULT_CA_BUNDLE = "$HOME\.config\appkit\vault-certs\ca.pem"
appkit-secrets login
appkit-secrets list
```

- `SECRET_PROVIDER=azure` with `AZURE_KEY_VAULT_URL=https://localhost:8443` works the same. A real `*.vault.azure.net` URL keeps using your Azure login.
- Both provider names share one login for the same vault. A login lasts 30 days from its last use.
- To keep projects apart in one vault, give each its own `SECRET_NAMESPACE`.
- Without `appkit-commons`, see [Use it as a local Azure Key Vault](azure-key-vault.md).

## Sign in to the web interface

Open [https://localhost:8443/ui](https://localhost:8443/ui).

1. Click **Sign in with GitHub**.

   ![The sign in page with the Sign in with GitHub button](images/login.png)

2. Open the link on the page and enter the code on GitHub.

   ![The sign in page shows a code to enter on GitHub](images/sign-in-code.png)

3. After GitHub confirms, the **Secrets** page opens.

A web session ends after 8 hours without use.

## Manage secrets

The **Secrets** page lists every secret with status, content type and dates. It never shows values.

![The Secrets page with a list of secrets](images/secrets.png)

| To | Do this |
|---|---|
| Find a secret | Search by name. |
| Create a secret | **Generate/Import**. Only name and value are required. |
| Add a version | **New version**. |
| Edit a version | Change enabled, dates, content type or tags. |
| See a value | **Show** (hides again after 30 seconds) or **Copy**. |
| Delete a secret | **Delete**. You can recover it later. |

Click a secret to see its versions, newest first.

![A secret with three versions, and the value of the current version shown](images/secret-detail.png)

![The form to create a secret](images/create-secret.png)

## Recover or purge a deleted secret

Open **Deleted secrets**. **Recover** brings a secret back. **Purge** removes it for good and asks you to type its name.

![The Deleted secrets page with Recover and Purge](images/deleted-secrets.png)
