"""The portal-style pages; they use the same services as the REST API."""

import logging
import secrets
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from appkit_vault.auth.providers import LoginError, PendingError, SlowDownError
from appkit_vault.auth.tokens import digest
from appkit_vault.context import Services, services
from appkit_vault.storage import secrets as store
from appkit_vault.ui.forms import properties_from
from appkit_vault.ui.pages import (
    SESSION_COOKIE,
    CheckedForm,
    Session,
    format_time,
    render,
    require_csrf,
    set_session_cookie,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ui")
Vault = Annotated[Services, Depends(services)]

DEVICE_COOKIE = "__Host-vault_device"
PAGE_SIZE = 25
# Session plus CSRF token, for routes that do not need the form itself.
Checked = Depends(require_csrf)


def _see_other(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


def _secret_path(name: str) -> str:
    return f"/ui/secrets/{quote(name, safe='')}"


# --- Sign in ----------------------------------------------------------------


@router.get("/login")
def login_page(request: Request) -> Response:
    return render(request, "login.html")


@router.post("/login")
def start_login(request: Request, vault: Vault) -> Response:
    try:
        flow = vault.logins.start_device("ui")
    except LoginError as exc:
        return render(request, "message.html", 400, message=exc.description)
    binding = secrets.token_urlsafe(32)
    flow.binding = digest(binding)
    response = render(
        request, "device.html", flow=flow, interval=max(flow.interval, 1) + 1
    )
    response.set_cookie(
        DEVICE_COOKIE,
        binding,
        max_age=900,
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return response


@router.get("/login/device/{flow_id}")
def poll_login(request: Request, flow_id: str, vault: Vault) -> Response:
    binding = request.cookies.get(DEVICE_COOKIE, "")
    try:
        if not binding:
            raise LoginError("This login was not started in this browser.")
        vault.logins.require_binding(flow_id, digest(binding))
        identity = vault.logins.poll(flow_id, "ui")
    except PendingError, SlowDownError:
        return render(request, "_status.html", status="Waiting for you to sign in…")
    except LoginError as exc:
        # 200, or htmx would not show the message.
        return render(request, "_status.html", status=exc.description, done=True)
    response = Response(status_code=204, headers={"HX-Redirect": "/ui"})
    set_session_cookie(response, vault.sessions.create(identity))
    response.delete_cookie(DEVICE_COOKIE, secure=True, httponly=True)
    return response


@router.post("/logout", dependencies=[Checked])
def logout(request: Request, vault: Vault) -> Response:
    vault.sessions.delete(request.cookies.get(SESSION_COOKIE, ""))
    response = _see_other("/ui/login")
    response.delete_cookie(SESSION_COOKIE, secure=True, httponly=True)
    return response


# --- Secrets ----------------------------------------------------------------


@router.get("")
def list_page(
    request: Request,
    vault: Vault,
    session: Session,
    q: str = "",
    sort: str = "name",
    order: str = "asc",
    page: int = 1,
) -> Response:
    records = vault.secrets.list_secrets()
    if q:
        records = [r for r in records if q.lower() in r.name.lower()]
    sort = sort if sort in {"name", "updated"} else "name"
    order = "desc" if order == "desc" else "asc"
    records.sort(
        key=lambda r: r.updated if sort == "updated" else r.name.lower(),
        reverse=order == "desc",
    )
    pages = max(1, (len(records) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(max(page, 1), pages)
    start = (page - 1) * PAGE_SIZE
    return render(
        request,
        "list.html",
        session=session,
        records=records[start : start + PAGE_SIZE],
        q=q,
        sort=sort,
        order=order,
        page=page,
        pages=pages,
    )


@router.get("/new")
def new_page(request: Request, session: Session) -> Response:
    return render(request, "create.html", session=session, name=None, fields={})


def _form_error(
    request: Request,
    session: Session,
    name: str | None,
    form: dict[str, str],
    message: str,
) -> Response:
    # The value is never sent back to the browser.
    fields = {key: value for key, value in form.items() if key != "value"}
    return render(
        request,
        "create.html",
        400,
        session=session,
        name=name,
        fields=fields,
        error=message,
    )


def _store(vault: Services, name: str, form: dict[str, str]) -> None:
    value = form.get("value", "")
    if not value:
        raise store.InvalidSecretError("The value must not be empty.")
    properties = store.SecretProperties(**properties_from(form))
    vault.secrets.set(name, value, properties)


@router.post("/secrets")
def create_secret(
    request: Request, vault: Vault, session: Session, form: CheckedForm
) -> Response:
    name = form.get("name", "").strip()
    try:
        store.validate_name(name)
        if any(r.name.lower() == name.lower() for r in vault.secrets.list_secrets()):
            raise store.InvalidSecretError(
                "A secret with this name exists; add a new version instead."
            )
        _store(vault, name, form)
    except store.SecretError as exc:
        return _form_error(request, session, None, form, str(exc))
    return _see_other(_secret_path(name))


@router.get("/secrets/{name}")
def detail_page(
    request: Request, name: str, vault: Vault, session: Session
) -> Response:
    versions = vault.secrets.list_versions(name)
    return render(
        request,
        "detail.html",
        session=session,
        name=versions[-1].name,
        versions=versions[::-1],
    )


@router.get("/secrets/{name}/new")
def new_version_page(
    request: Request, name: str, vault: Vault, session: Session
) -> Response:
    latest = vault.secrets.properties(name)
    fields = {"content_type": latest.properties.content_type or "", "enabled": "on"}
    return render(
        request, "create.html", session=session, name=latest.name, fields=fields
    )


@router.post("/secrets/{name}/new")
def create_version(
    request: Request, name: str, vault: Vault, session: Session, form: CheckedForm
) -> Response:
    latest = vault.secrets.properties(name)
    try:
        _store(vault, latest.name, form)
    except store.SecretError as exc:
        return _form_error(request, session, latest.name, form, str(exc))
    return _see_other(_secret_path(latest.name))


def _edit_fields(record: store.SecretRecord) -> dict[str, str]:
    properties = record.properties
    pattern = "%Y-%m-%dT%H:%M"

    return {
        "content_type": properties.content_type or "",
        "enabled": "on" if properties.enabled else "",
        "activates": format_time(properties.nbf, pattern),
        "expires": format_time(properties.exp, pattern),
        "tags": ", ".join(f"{k}={v}" for k, v in (properties.tags or {}).items()),
    }


@router.get("/secrets/{name}/versions/{version}/edit")
def edit_page(
    request: Request, name: str, version: str, vault: Vault, session: Session
) -> Response:
    record = vault.secrets.properties(name, version)
    return render(
        request,
        "edit.html",
        session=session,
        record=record,
        fields=_edit_fields(record),
    )


@router.post("/secrets/{name}/versions/{version}")
def update_version(
    request: Request,
    name: str,
    version: str,
    vault: Vault,
    session: Session,
    form: CheckedForm,
) -> Response:
    record = vault.secrets.properties(name, version)
    try:
        vault.secrets.update(name, version, properties_from(form))
    except store.SecretError as exc:
        return render(
            request,
            "edit.html",
            400,
            session=session,
            record=record,
            fields=form,
            error=str(exc),
        )
    return _see_other(_secret_path(record.name))


@router.post("/secrets/{name}/versions/{version}/reveal", dependencies=[Checked])
def reveal(request: Request, name: str, version: str, vault: Vault) -> Response:
    try:
        value = vault.secrets.get(name, version).value
    except store.DisabledError:
        return render(
            request, "_status.html", status="Disabled; enable it to see the value."
        )
    logger.debug("Value of secret %s shown in the web interface", name)
    return render(request, "_value.html", value=value)


@router.post("/secrets/{name}/versions/{version}/value", dependencies=[Checked])
def copy_value(name: str, version: str, vault: Vault) -> Response:
    try:
        value = vault.secrets.get(name, version).value
    except store.DisabledError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    logger.debug("Value of secret %s copied in the web interface", name)
    return JSONResponse({"value": value})


@router.post("/secrets/{name}/delete", dependencies=[Checked])
def delete_secret(name: str, vault: Vault) -> Response:
    vault.secrets.delete(name)
    return _see_other("/ui")


# --- Deleted secrets --------------------------------------------------------


@router.get("/deleted")
def deleted_page(request: Request, vault: Vault, session: Session) -> Response:
    return render(
        request,
        "deleted.html",
        session=session,
        records=vault.secrets.list_deleted(),
    )


@router.post("/deleted/{name}/recover", dependencies=[Checked])
def recover(name: str, vault: Vault) -> Response:
    vault.secrets.recover(name)
    return _see_other("/ui/deleted")


@router.post("/deleted/{name}/purge")
def purge(
    request: Request, name: str, vault: Vault, session: Session, form: CheckedForm
) -> Response:
    record = vault.secrets.get_deleted(name)
    if form.get("confirm", "").lower() != record.name.lower():
        return render(
            request,
            "deleted.html",
            400,
            session=session,
            records=vault.secrets.list_deleted(),
            error=f"Type the name '{record.name}' to purge it.",
        )
    vault.secrets.purge(name)
    return _see_other("/ui/deleted")
