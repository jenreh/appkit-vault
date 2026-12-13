"""Request bodies and response shapes of the Key Vault secrets API."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr

from appkit_vault.storage.secrets import PropertyChanges, SecretProperties, SecretRecord

RECOVERY_LEVEL = "Recoverable+Purgeable"
RECOVERABLE_DAYS = 90


class Attributes(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: StrictBool | None = None
    nbf: StrictInt | None = None
    exp: StrictInt | None = None


class UpdateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    content_type: StrictStr | None = Field(default=None, alias="contentType")
    attributes: Attributes | None = None
    tags: dict[StrictStr, StrictStr] | None = None

    def changes(self) -> PropertyChanges:
        """Only the properties the request names."""
        changes: dict[str, Any] = {
            key: getattr(self, key)
            for key in ("content_type", "tags")
            if key in self.model_fields_set
        }
        if self.attributes is not None:
            changes |= self.attributes.model_dump(exclude_unset=True)
        if changes.get("enabled", True) is None:
            del changes["enabled"]
        return PropertyChanges(**changes)


class SetBody(UpdateBody):
    value: StrictStr

    def properties(self) -> SecretProperties:
        return self.changes().apply(SecretProperties())


def _compact(data: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in data.items() if value is not None}


def attributes(record: SecretRecord) -> dict[str, Any]:
    properties = record.properties
    return _compact(
        {
            "enabled": properties.enabled,
            "nbf": properties.nbf,
            "exp": properties.exp,
            "created": record.created,
            "updated": record.updated,
            "recoveryLevel": RECOVERY_LEVEL,
            "recoverableDays": RECOVERABLE_DAYS,
        }
    )


def bundle(record: SecretRecord, base: str) -> dict[str, Any]:
    return _compact(
        {
            "value": record.value,
            "id": f"{base}/secrets/{record.name}/{record.version}",
            "contentType": record.properties.content_type,
            "attributes": attributes(record),
            "tags": record.properties.tags,
        }
    )


def item(record: SecretRecord, base: str, *, versioned: bool) -> dict[str, Any]:
    """A list entry; lists never carry values."""
    identifier = f"{base}/secrets/{record.name}"
    if versioned:
        identifier = f"{identifier}/{record.version}"
    return _compact(
        {
            "id": identifier,
            "contentType": record.properties.content_type,
            "attributes": attributes(record),
            "tags": record.properties.tags,
        }
    )


def deleted(record: SecretRecord, base: str, *, listed: bool = False) -> dict[str, Any]:
    data = item(record, base, versioned=False) if listed else bundle(record, base)
    data["recoveryId"] = f"{base}/deletedsecrets/{record.name}"
    data["deletedDate"] = record.deleted_at
    return data
