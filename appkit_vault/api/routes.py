"""Subset of the Azure Key Vault secrets REST API."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ValidationError

from appkit_vault.api import schemas
from appkit_vault.api.errors import KeyVaultError, bad_parameter
from appkit_vault.auth.tokens import AUDIENCE, InvalidTokenError
from appkit_vault.context import Services, services
from appkit_vault.http import Body
from appkit_vault.storage.secrets import SecretRecord, validate_name

# The specification names 7.4 and 7.5; newer versions are what current SDKs
# send by default and do not differ for this subset.
API_VERSIONS = frozenset({"7.4", "7.5", "7.6", "2025-07-01", "2026-04-01"})
MAX_PAGE = 25
MAX_DIGITS = 9


def base_url(request: Request) -> str:
    """`https://<host>`; the guard middleware already checked the host."""
    return f"https://{request.headers['host']}"


def require_token(
    request: Request, vault: Annotated[Services, Depends(services)]
) -> None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value:
        try:
            vault.tokens.verify(value)
        except InvalidTokenError:
            pass
        else:
            return
    challenge = (
        f'Bearer authorization="{base_url(request)}/auth", resource="{AUDIENCE}"'
    )
    raise KeyVaultError(
        401,
        "Unauthorized",
        "A valid bearer token is required.",
        headers={"WWW-Authenticate": challenge},
    )


def require_api_version(request: Request) -> None:
    if request.query_params.get("api-version") not in API_VERSIONS:
        raise bad_parameter(
            "A supported api-version is required: " + ", ".join(sorted(API_VERSIONS))
        )


router = APIRouter(dependencies=[Depends(require_token), Depends(require_api_version)])
Vault = Annotated[Services, Depends(services)]
Base = Annotated[str, Depends(base_url)]


def _parse[Model: BaseModel](model: type[Model], body: bytes) -> Model:
    try:
        return model.model_validate_json(body)
    except ValidationError as exc:
        # Field names only: the message must not repeat the request.
        fields = sorted({".".join(map(str, e["loc"])) or "body" for e in exc.errors()})
        raise bad_parameter(f"Invalid request body: {', '.join(fields)}") from exc


def _number(request: Request, name: str, default: int) -> int:
    raw = request.query_params.get(name)
    if raw is None:
        return default
    if not raw.isdecimal() or len(raw) > MAX_DIGITS:
        raise bad_parameter(f"{name} must be a number.")
    return int(raw)


def _page(request: Request, records: list[dict[str, Any]]) -> dict[str, Any]:
    size = _number(request, "maxresults", MAX_PAGE)
    if not 1 <= size <= MAX_PAGE:
        raise bad_parameter(f"maxresults must be between 1 and {MAX_PAGE}.")
    start = _number(request, "$skiptoken", 0)
    following = None
    if start + size < len(records):
        url = request.url.include_query_params(**{"$skiptoken": start + size})
        following = f"{base_url(request)}{url.path}?{url.query}"
    return {"value": records[start : start + size], "nextLink": following}


@router.get("/secrets")
def list_secrets(request: Request, vault: Vault, base: Base) -> dict[str, Any]:
    records = vault.secrets.list_secrets()
    return _page(request, [schemas.item(r, base, versioned=False) for r in records])


@router.get("/secrets/{name}/versions")
def list_versions(
    name: str, request: Request, vault: Vault, base: Base
) -> dict[str, Any]:
    records = vault.secrets.list_versions(validate_name(name))
    return _page(request, [schemas.item(r, base, versioned=True) for r in records])


@router.put("/secrets/{name}")
def set_secret(name: str, body: Body, vault: Vault, base: Base) -> dict[str, Any]:
    data = _parse(schemas.SetBody, body)
    record = vault.secrets.set(name, data.value, data.properties())
    return schemas.bundle(record, base)


# The SDK sends a trailing slash when it asks for the latest version.
@router.get("/secrets/{name}")
@router.get("/secrets/{name}/")
@router.get("/secrets/{name}/{version}")
def get_secret(
    name: str, vault: Vault, base: Base, version: str = ""
) -> dict[str, Any]:
    record = vault.secrets.get(validate_name(name), version or None)
    return schemas.bundle(record, base)


@router.patch("/secrets/{name}/")
@router.patch("/secrets/{name}/{version}")
def update_secret(
    name: str, body: Body, vault: Vault, base: Base, version: str = ""
) -> dict[str, Any]:
    changes = _parse(schemas.UpdateBody, body).changes()
    record = vault.secrets.update(validate_name(name), version or None, changes)
    return schemas.bundle(record, base)


@router.delete("/secrets/{name}")
def delete_secret(name: str, vault: Vault, base: Base) -> dict[str, Any]:
    return schemas.deleted(vault.secrets.delete(validate_name(name)), base)


@router.get("/deletedsecrets")
def list_deleted(request: Request, vault: Vault, base: Base) -> dict[str, Any]:
    records: list[SecretRecord] = vault.secrets.list_deleted()
    return _page(request, [schemas.deleted(r, base, listed=True) for r in records])


@router.get("/deletedsecrets/{name}")
def get_deleted(name: str, vault: Vault, base: Base) -> dict[str, Any]:
    return schemas.deleted(vault.secrets.get_deleted(validate_name(name)), base)


@router.delete("/deletedsecrets/{name}", status_code=204)
def purge(name: str, vault: Vault) -> Response:
    vault.secrets.purge(validate_name(name))
    return Response(status_code=204)


@router.post("/deletedsecrets/{name}/recover")
def recover(name: str, vault: Vault, base: Base) -> dict[str, Any]:
    return schemas.bundle(vault.secrets.recover(validate_name(name)), base)
