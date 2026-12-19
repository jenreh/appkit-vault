---
name: verify
description: Check a change to appkit-vault in a running vault, not only in tests. Use before committing changes to the API, sign-in, storage, encryption, TLS, CLI or web UI.
---

# Verify a change

Never test against the installed vault: it holds real secrets on port 8443.

1. Run `task test`.
2. Start a throwaway vault and drive it with the real `azure-keyvault-secrets`
   client:

   ```bash
   uv run python .agents/skills/verify/drive.py
   ```

   It uses a temporary folder, a fake GitHub and port 8444.
3. Exercise what you changed, including one case that should fail:
   - API: add the calls to a copy of `round_trip` outside the repo, or run the
     server with `--keep` and send requests.
   - Web UI: run with `--keep` in the background and open
     `https://localhost:8444/ui`. Sign-in succeeds without GitHub. The browser
     warns about the temporary CA.
   - CLI: run with `--keep` in the background. The printed CA path is
     `<folder>/certs/ca.pem`; pass that folder as `--data-dir`:
     `VAULT_PASSPHRASE_STORE=file uv run appkit-vault list --data-dir <folder>`.
     Without that variable the command can use the keychain.
4. Report the commands and their output. Say what you could not check.

Not covered: real GitHub sign-in, the keychain, launchd or Windows tasks, and
container DNS.
