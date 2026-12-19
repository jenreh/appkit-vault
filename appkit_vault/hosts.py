"""The names under which this machine reaches the vault."""

import ipaddress

APPLE_CONTAINER_HOST = "host.container.internal"

# The container names reach a vault on the host: Apple Container, Docker Desktop
# and OrbStack, Podman.
LOCAL_NAMES = (
    "localhost",
    "127.0.0.1",
    "::1",
    APPLE_CONTAINER_HOST,
    "host.docker.internal",
    "host.containers.internal",
)


def host_header_form(name: str) -> str:
    """How `name` appears in a Host header: IPv6 addresses in brackets."""
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return name
    return f"[{name}]" if address.version == 6 else name
