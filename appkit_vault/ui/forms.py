"""Turn submitted form fields into secret properties."""

from datetime import UTC, datetime
from typing import Any

from appkit_vault.storage.secrets import InvalidSecretError


def parse_date(value: str) -> int | None:
    if not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.strip())
    except ValueError:
        raise InvalidSecretError("Dates look like 2030-01-31T12:00.") from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return int(moment.timestamp())


def parse_tags(value: str) -> dict[str, str] | None:
    tags: dict[str, str] = {}
    for item in (part.strip() for part in value.split(",")):
        if not item:
            continue
        key, separator, tag_value = item.partition("=")
        if not separator or not key.strip():
            raise InvalidSecretError("Tags look like name=value, name=value.")
        tags[key.strip()] = tag_value.strip()
    return tags or None


def properties_from(form: dict[str, str]) -> dict[str, Any]:
    return {
        "content_type": form.get("content_type", "").strip() or None,
        "enabled": form.get("enabled") == "on",
        "nbf": parse_date(form.get("activates", "")),
        "exp": parse_date(form.get("expires", "")),
        "tags": parse_tags(form.get("tags", "")),
    }
