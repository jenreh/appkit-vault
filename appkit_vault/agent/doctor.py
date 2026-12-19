"""`appkit-vault doctor`: read-only checks of the vault and of container access."""

import configparser
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from appkit_vault.agent.container_dns import DnsRuleState
from appkit_vault.hosts import APPLE_CONTAINER_HOST

WSL_CONFIG = Path.home() / ".wslconfig"
PORT = 8443


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str
    # A failed required check makes `doctor` exit 1; others only warn.
    required: bool = False


class DnsRule(Protocol):
    def state(self) -> DnsRuleState: ...


def render(check: Check) -> str:
    mark = "ok" if check.ok else "FAIL" if check.required else "warn"
    return f"{mark:<5} {check.label}: {check.detail}"


def wsl_mirrored(config: Path = WSL_CONFIG) -> bool:
    """True when WSL2 shares the Windows network, so 127.0.0.1 is the host's."""
    parser = configparser.ConfigParser()
    try:
        parser.read_string(config.read_text(encoding="utf-8-sig"))
    except OSError, configparser.Error:
        return False
    mode = parser.get("wsl2", "networkingMode", fallback="")
    return mode.strip().lower() == "mirrored"


def _url(host: str) -> str:
    return f"https://{host}:{PORT}"


def vault_checks(
    *,
    running: bool,
    health_error: str | None,
    ca: Path,
    service_error: str | None = None,
) -> list[Check]:
    service = "running" if running else "not running; run `appkit-vault agent install`"
    return [
        Check("Background service", running, service_error or service, True),
        Check(
            "HTTPS",
            health_error is None,
            f"{_url('127.0.0.1')}/healthz answers"
            if health_error is None
            else f"no answer ({health_error})",
            True,
        ),
        Check(
            "CA certificate",
            ca.is_file(),
            f"{ca}; mount its folder into containers"
            if ca.is_file()
            else f"{ca} missing; start the vault once",
            True,
        ),
    ]


def _apple_container(dns: DnsRule | None) -> Check:
    state = dns.state() if dns is not None else None
    if state is not None and state.active:
        return Check("Apple Container", True, _url(APPLE_CONTAINER_HOST))
    reason = state.describe() if state is not None else "unknown"
    return Check(
        "Apple Container",
        False,
        f"{_url(APPLE_CONTAINER_HOST)} needs `appkit-vault agent install "
        f"--container-dns` ({reason})",
    )


def _wsl(config: Path) -> Check:
    if wsl_mirrored(config):
        return Check(
            "Docker Engine in WSL2",
            True,
            f"{_url('localhost')} from containers started with --network host",
        )
    return Check(
        "Docker Engine in WSL2",
        False,
        f"set networkingMode=mirrored under [wsl2] in {config}, run `wsl --shutdown`,"
        " then use --network host",
    )


def container_checks(
    platform: str, dns: DnsRule | None, wsl_config: Path = WSL_CONFIG
) -> list[Check]:
    """Which container runtimes reach the vault, and how."""
    desktop = _url("host.docker.internal")
    podman = Check("Podman", True, _url("host.containers.internal"))
    if platform == "darwin":
        return [
            Check("Docker Desktop / OrbStack", True, desktop),
            podman,
            _apple_container(dns),
        ]
    if platform == "win32":
        return [Check("Docker Desktop", True, desktop), podman, _wsl(wsl_config)]
    return [
        Check(
            "Docker Engine / Podman",
            True,
            f"{_url('localhost')} from containers started with --network host",
        )
    ]
