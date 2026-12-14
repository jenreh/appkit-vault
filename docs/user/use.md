---
sources:
  - appkit_vault/ui/
  - appkit_vault/cli.py
  - appkit_vault/api/
---

# Use the vault

Applications use the Key Vault API. People use the web interface or the `appkit-vault` command line.

## From an application

Any Azure Key Vault client works. Point it at `https://localhost:8443`, sign in with the GitHub device flow of the vault, pass the CA in `~/.config/appkit/vault-certs/ca.pem`, and turn off the Key Vault challenge check. [Use it as a local Azure Key Vault](azure-key-vault.md) shows how for Python, .NET, JavaScript and plain HTTP.

- A login lasts 30 days from its last use. The access token lasts one hour; renew it with the refresh token.
- To keep projects apart in one vault, give the secret names of each project their own prefix, e.g. `myapp-db-password`.
- From a container, use the [URL for your runtime](index.md#reach-the-vault-from-a-container).

## From the command line

`add`, `update`, `delete` and `list` work on the local store directly. It needs no sign in, and the vault does not have to run.

| To | Run |
|---|---|
| Add a secret | `appkit-vault add <name>` |
| Add a new version | `appkit-vault update <name>` |
| Delete a secret | `appkit-vault delete <name>` |
| List the names | `appkit-vault list` |

`add` and `update` ask for the value with a hidden prompt, or read it from stdin:

```bash
openssl rand -hex 32 | appkit-vault add session-key --content-type text/plain
```

The value never goes on the command line, so it stays out of your shell history. `update` keeps the content type and tags of the current version. A deleted secret can be recovered or purged in the web interface.

### Tab completion

Install completion for your shell (zsh, bash, fish or PowerShell) once, then open a new terminal:

```bash
appkit-vault --install-completion
```

Tab then completes commands and options, and the secret names for `update` and `delete`. Completion reads only the names, so it never unlocks the store or asks for a passphrase. `appkit-vault --show-completion` prints the script instead, if you want to add it to your shell setup yourself.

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
| Create a secret | **Add secret** in the menu bar. Only name and value are required. |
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
