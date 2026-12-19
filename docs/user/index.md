---
outline: [2, 3]
sources:
  - appkit_vault/cli.py
  - appkit_vault/config.py
  - appkit_vault/agent/
  - appkit_vault/trust.py
---

# Get started

Follow these steps in order to set up the vault on your machine. You need a GitHub account, Python 3.14 and [uv](https://docs.astral.sh/uv/).

> [!WARNING]
> The vault is for development only. Do not use it in production.

## Create the GitHub OAuth app

You sign in to the vault with GitHub, so the vault needs an OAuth app.

1. On GitHub, open **Settings > Developer settings > OAuth Apps > New OAuth App**.
2. Enter any name, and `https://localhost:8443` as homepage and callback URL.
3. Check **Enable Device Flow** and save.
4. Copy the **Client ID**. You do not need a client secret.

## Install the vault

```bash
uv tool install appkit-vault
```

## Configure the vault

Create the settings folder. On macOS and Linux:

```bash
mkdir -p ~/.config/appkit-vault
```

On Windows, in PowerShell:

```powershell
New-Item -ItemType Directory -Force "$HOME\.config\appkit-vault"
```

In this folder, create a file named `vault.env` with your client ID and your GitHub login:

```bash
VAULT_GITHUB_CLIENT_ID=<client id>
VAULT_ALLOWED_PRINCIPALS=github:<your login>
```

## Start the vault

```bash
appkit-vault agent install
```

The vault now runs in the background. On macOS and Windows it also starts again when you log in. On Linux, run the command again after a restart.

## Trust the certificate

The vault creates its own certificate on the first start. Make your browsers accept it:

```bash
appkit-vault trust
```

Confirm if your system asks, then restart your browser. If the command says that `ca.pem` is missing, the vault is still starting. Wait a few seconds and run it again.

> [!NOTE]
> On Linux this covers Chrome and Chromium only. For Firefox and other programs, see [Other programs on Linux](run.md#other-programs-on-linux).

## Sign in

1. Open [https://localhost:8443/ui](https://localhost:8443/ui) and click **Sign in with GitHub**.
2. Open the link on the page and enter the code on GitHub.

When the **Secrets** page opens, the vault is ready.

If something does not work, run `appkit-vault doctor` or see [Troubleshooting](settings.md#troubleshooting).

## Next steps

- [Add your first secret](use.md) in the browser or on the command line.
- [Connect your application](azure-key-vault.md) with an Azure SDK or plain HTTP.
- [Reach the vault from a container](containers.md).
- [Stop, upgrade or check the vault](run.md).
