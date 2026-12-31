---
outline: [2, 3]
sources:
  - appkit_vault/config.py
  - appkit_vault/factory.py
  - appkit_vault/cli.py
  - appkit_vault/storage/engines.py
---

# Use PostgreSQL

By default the vault keeps its data in a SQLite file. With PostgreSQL, an application on a server can read the secrets from the database it already has. The application uses the vault as a library, so no vault server runs next to it.

## Set up the store

1. Install the vault with the PostgreSQL driver:

   ```bash
   uv tool install "appkit-vault[postgres]"
   ```

2. Write a long random passphrase to a file that only the operator and the application can read:

   ```bash
   (umask 077 && openssl rand -base64 48 > vault-passphrase)
   ```

3. Set these variables:

   | Variable | Meaning |
   |---|---|
   | `VAULT_DATABASE_URL` | `postgresql://<user>:<password>@<host>/<database>` |
   | `VAULT_PASSPHRASE_FILE` | Path of the passphrase file. |
   | `VAULT_PASSPHRASE` | The passphrase itself, if a file is not possible. Set only one of the two. |

4. Create the store and add a secret:

   ```bash
   appkit-vault init
   appkit-vault add <name>
   ```

The tables are in the schema `vault`. The vault never writes the passphrase to the database or a log.

> [!WARNING]
> Without the passphrase nobody can read the secrets again. Keep a copy apart from the database backup.

## Read secrets in an application

```python
from appkit_vault.factory import open_reader

reader = open_reader()
password = reader.get("db-password")
```

`open_reader()` uses the variables above and changes nothing. A database user with `USAGE` on the schema `vault` and `SELECT` on its tables is enough. It fails if there is no store or the passphrase is wrong.

## Replace the passphrase

The values stay as they are, because the passphrase only protects the data key.

1. Write the new passphrase to a second file.
2. Run this with the old settings:

   ```bash
   appkit-vault rotate-key --new-passphrase-file <new file>
   ```

3. Put the new passphrase in the place of the old one, and restart the applications.

Running applications have the data key in memory and keep working until their restart.

| Interrupted | What to do |
|---|---|
| Before "Passphrase rotated" | Run the command again. It works with the old and with the new passphrase. |
| Before the last step | An application that restarts reports a wrong passphrase. Do the last step. |

> [!NOTE]
> A database backup from before the rotation still needs the old passphrase.

## Back up

Back up the database with `pg_dump`, and keep the passphrase in another place. The dump holds the secrets only encrypted, but their names, tags and dates are readable.
