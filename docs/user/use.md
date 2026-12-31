---
outline: [2, 3]
sources:
  - appkit_vault/ui/
  - appkit_vault/cli.py
  - appkit_vault/trust.py
  - appkit_vault/api/
---

# Use the vault

Applications use the Key Vault API. People use the web interface or the `appkit-vault` command line.

## From an application

Any Azure Key Vault client works. [Use it as a local Azure Key Vault](azure-key-vault.md) shows how for Python, .NET, JavaScript and plain HTTP. From a container, use the [URL for your runtime](containers.md#reach-the-vault-from-a-container).

To keep projects apart in one vault, give the secret names of each project their own prefix, e.g. `myapp-db-password`.

## From the command line

### Manage secrets in the terminal

`add`, `update`, `delete` and `list` work on the local store directly. They need no sign in, and the vault does not have to run.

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

The value never goes on the command line, so it stays out of your shell history. `update` keeps the content type and tags of the current version. You can [recover or purge](#recover-or-purge-a-deleted-secret) a deleted secret in the web interface.

### Set up and check the vault

| To | Run |
|---|---|
| Make your browsers accept the certificate | `appkit-vault trust`, see [The certificate](run.md#the-certificate) |
| Run the vault in this terminal or in the background | `appkit-vault serve` or `appkit-vault agent install`, see [Run the vault](run.md#start-and-stop) |
| Check the vault and container access | `appkit-vault doctor` |
| Replace the passphrase | `appkit-vault rotate-key`, see [Encryption](settings.md#encryption) |

Add `--help` to any command to see its options.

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

### Sign in with a passkey

After you have signed in with GitHub once, you can add a passkey. Next time you use your fingerprint, face, PIN or security key instead of a GitHub code.

1. Make sure your browser accepts the certificate, see [The certificate](run.md#the-certificate). Browsers can refuse passkeys on a page with a certificate warning.
2. Sign in and open **Passkeys** in the menu bar.
3. Enter a name, e.g. `Laptop`, click **Add passkey** and follow your browser.

   ![The Passkeys page with one passkey](images/passkeys.png)

The sign in page then shows **Sign in with a passkey**. **Sign in with GitHub** still works, e.g. on a device without a passkey.

- A passkey works only on the host name where you added it. One from `https://localhost:8443` does not work on `https://host.docker.internal:8443`. IP addresses such as `127.0.0.1` do not support passkeys.
- Passkeys are for the web interface. API clients still [sign in with GitHub](azure-key-vault.md#get-an-access-token).
- To stop a passkey from working, e.g. after you lose a device, click **Remove** on the **Passkeys** page. This does not end web sessions that are already open.

## Manage secrets

The **Secrets** page lists every secret with status, content type and dates. It never shows values.

![The Secrets page with a list of secrets](images/secret-list.png)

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

A deleted secret stays in the vault until you purge it. Until then, you cannot use its name for a new secret.

![A secret is active, then deleted. From there you can recover it or purge it for good](../diagrams/secret-lifecycle.svg)

Open **Deleted secrets**. **Recover** brings a secret back. **Purge** removes it for good and asks you to type its name.

![The Deleted secrets page with Recover and Purge](images/deleted-secrets.png)
