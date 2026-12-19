"""Add the vault's CA to the trust store that the user's browsers read.

Only stores of the current user are touched, so no administrator rights are needed.
"""

import sys
from pathlib import Path

from appkit_vault.agent.service import Runner, check, run_command

NICKNAME = "appkit-vault"


def _macos(ca: Path, home: Path, run: Runner) -> str:
    keychain = home / "Library" / "Keychains" / "login.keychain-db"
    command = ["security", "add-trusted-cert", "-r", "trustRoot", "-p", "ssl"]
    check(run([*command, "-k", str(keychain), str(ca)]))
    return "Trusted in the login keychain. Restart an open browser."


def _windows(ca: Path, _home: Path, run: Runner) -> str:
    check(run(["certutil", "-user", "-addstore", "Root", str(ca)]))
    return "Trusted in your root certificate store. Restart an open browser."


def _linux(ca: Path, home: Path, run: Runner) -> str:
    """Chrome and Chromium read the NSS database; Firefox has its own store."""
    database = home / ".pki" / "nssdb"
    store = ["certutil", "-d", f"sql:{database}"]
    try:
        if not (database / "cert9.db").is_file():
            database.mkdir(mode=0o700, parents=True, exist_ok=True)
            check(run([*store, "-N", "--empty-password"]))
        # Drops the CA of an earlier run; fails when there is none.
        run([*store, "-D", "-n", NICKNAME])
        check(run([*store, "-A", "-t", "C,,", "-n", NICKNAME, "-i", str(ca)]))
    except FileNotFoundError as exc:
        raise RuntimeError(
            "certutil is missing; install libnss3-tools (Debian, Ubuntu) "
            "or nss-tools (Fedora)."
        ) from exc
    return (
        "Trusted for Chrome and Chromium. Restart an open browser. "
        f"In Firefox, import {ca} under Settings > Certificates."
    )


def trust_ca(
    ca: Path,
    *,
    platform: str = sys.platform,
    home: Path | None = None,
    run: Runner = run_command,
) -> str:
    """Trust `ca` for this user; returns what the user should know next."""
    if not ca.is_file():
        raise RuntimeError(f"{ca} is missing; start the vault once.")
    install = {"darwin": _macos, "win32": _windows}.get(platform, _linux)
    return install(ca, home or Path.home(), run)
