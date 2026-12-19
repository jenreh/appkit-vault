"""macOS: keep Apple Container's `host.container.internal` working after a reboot.

`container system dns create --localhost` writes `/etc/resolver/containerization.<name>`,
the pf anchor file `/etc/pf.anchors/com.apple.container` and a `load anchor` line in
`/etc/pf.conf`. All of them survive a reboot, but macOS boots with pf disabled, so the
redirect to 127.0.0.1 is dead until pf is enabled again.

A root LaunchDaemon reloads the anchor and enables pf at boot. It runs only the
root-owned `/bin/sh` and `/sbin/pfctl` on root-owned files: the `container` binary
belongs to the user (Homebrew), so a root job must never run it.
"""

import plistlib
import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from appkit_vault.agent.launchd import LABEL
from appkit_vault.agent.service import Runner, Sleeper, check, run_command
from appkit_vault.hosts import APPLE_CONTAINER_HOST

DAEMON_LABEL = f"{LABEL}.container-dns"
DAEMON_PLIST = Path("/Library/LaunchDaemons") / f"{DAEMON_LABEL}.plist"
RESOLVER_FILE = Path("/etc/resolver") / f"containerization.{APPLE_CONTAINER_HOST}"
ANCHOR = "com.apple/container"
ANCHOR_FILE = Path("/etc/pf.anchors/com.apple.container")
PFCTL = "/sbin/pfctl"
UNLOAD_POLL = 0.2
UNLOAD_POLLS = 50

# -E takes an enable reference instead of switching pf on for everybody (-e).
BOOT_SCRIPT = f"{PFCTL} -a {ANCHOR} -f {ANCHOR_FILE.as_posix()} && {PFCTL} -E"


def build_daemon_plist() -> dict[str, object]:
    return {
        "Label": DAEMON_LABEL,
        "ProgramArguments": ["/bin/sh", "-c", BOOT_SCRIPT],
        "RunAtLoad": True,
        "StandardOutPath": "/dev/null",
        "StandardErrorPath": "/dev/null",
    }


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


@dataclass(frozen=True)
class DnsRuleState:
    resolver: bool
    redirect: bool
    daemon: bool

    @property
    def active(self) -> bool:
        return self.resolver and self.redirect and self.daemon

    def describe(self) -> str:
        if self.active:
            return "active"
        missing = [
            text
            for present, text in (
                (self.resolver, "no resolver domain"),
                (self.redirect, "no pf redirect"),
                (self.daemon, "no boot daemon"),
            )
            if not present
        ]
        return ", ".join(missing)


class ContainerDns:
    """Install, remove and inspect the rule; changes go through interactive sudo."""

    def __init__(
        self,
        redirect_ip: str,
        *,
        run: Runner = run_command,
        sleep: Sleeper = time.sleep,
        container: str | None = None,
        resolver_file: Path = RESOLVER_FILE,
        anchor_file: Path = ANCHOR_FILE,
        daemon_plist: Path = DAEMON_PLIST,
    ) -> None:
        self._ip = redirect_ip
        self._run = run
        self._sleep = sleep
        self._container = container or shutil.which("container")
        self._resolver = resolver_file
        self._anchor = anchor_file
        self._plist = daemon_plist
        self._service = f"system/{DAEMON_LABEL}"

    @property
    def redirect_ip(self) -> str:
        return self._ip

    def state(self) -> DnsRuleState:
        resolver = f"options localhost:{self._ip}" in _read(self._resolver)
        redirect = f"to {self._ip} -> 127.0.0.1" in _read(self._anchor)
        return DnsRuleState(resolver, redirect, self._plist.is_file())

    def is_installed(self) -> bool:
        return self._plist.is_file()

    def install(self) -> str:
        """Create the rule if needed and keep it alive with the boot daemon."""
        state = self.state()
        if not (state.resolver and state.redirect):
            if self._resolver.exists():
                self._dns("delete", APPLE_CONTAINER_HOST)
            self._dns("create", APPLE_CONTAINER_HOST, "--localhost", self._ip)
        with tempfile.TemporaryDirectory() as folder:
            draft = Path(folder) / self._plist.name
            draft.write_bytes(plistlib.dumps(build_daemon_plist()))
            install = ["install", "-o", "root", "-g", "wheel", "-m", "644"]
            self._sudo(*install, str(draft), str(self._plist))
        self._unload()
        # RunAtLoad: the daemon enables the redirect right away, not only at boot.
        self._sudo("launchctl", "bootstrap", "system", str(self._plist))
        return str(self._plist)

    def uninstall(self) -> bool:
        """Remove the daemon and the rule; pf stays enabled until the next boot."""
        removed = False
        if self._plist.exists():
            self._unload()
            self._sudo("rm", "-f", str(self._plist))
            removed = True
        if self._resolver.exists():
            self._dns("delete", APPLE_CONTAINER_HOST)
            removed = True
        return removed

    def _dns(self, *args: str) -> None:
        if self._container is None:
            raise RuntimeError(
                "The Apple Container CLI `container` is not on PATH; install it first."
            )
        self._sudo(self._container, "system", "dns", *args)

    def _sudo(self, *command: str) -> None:
        check(self._run(["sudo", *command]))

    def _unload(self) -> None:
        """`bootout` returns before launchd has removed the job, so wait for it."""
        self._run(["sudo", "launchctl", "bootout", self._service])
        for _ in range(UNLOAD_POLLS):
            if self._run(["launchctl", "print", self._service]).returncode != 0:
                return
            self._sleep(UNLOAD_POLL)
