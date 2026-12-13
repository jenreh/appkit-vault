"""The names under which this machine reaches the vault."""

import ipaddress

# The container names reach a vault on the host (Apple Container, Docker Desktop).
LOCAL_NAMES = (
    "localhost",
    "127.0.0.1",
    "::1",
    "host.container.internal",
    "host.docker.internal",
)


def host_header_form(name: str) -> str:
    """How `name` appears in a Host header: IPv6 addresses in brackets."""
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return name
    return f"[{name}]" if address.version == 6 else name
