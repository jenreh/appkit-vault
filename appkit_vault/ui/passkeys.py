"""Adding, removing and signing in with passkeys; `passkeys.js` calls the JSON routes."""

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from appkit_vault.auth.passkeys import CHALLENGE_LIFETIME, Challenge, Site
from appkit_vault.auth.providers import DeniedError, LoginError
from appkit_vault.context import Services, services
from appkit_vault.http import Body
from appkit_vault.ui.pages import Session, render, require_csrf, set_session_cookie

CHALLENGE_COOKIE = "__Host-vault_passkey"
PAGE = "/ui/passkeys"

router = APIRouter(prefix="/ui")
Vault = Annotated[Services, Depends(services)]
Checked = Depends(require_csrf)


def current_site(request: Request) -> Site:
    # The guard has already checked the Host header.
    return Site.from_host_header(request.headers["host"])


CurrentSite = Annotated[Site, Depends(current_site)]


def _json_body(body: Body) -> Any:
    try:
        return json.loads(body)
    except ValueError:
        return None


JsonBody = Annotated[Any, Depends(_json_body)]


def _refused(exc: LoginError) -> Response:
    status = 403 if isinstance(exc, DeniedError) else 400
    return JSONResponse({"error": exc.description}, status_code=status)


def _challenge_response(challenge: Challenge) -> Response:
    response = JSONResponse(challenge.options)
    response.set_cookie(
        CHALLENGE_COOKIE,
        challenge.id,
        max_age=CHALLENGE_LIFETIME,
        secure=True,
        httponly=True,
        samesite="strict",
    )
    return response


def _done(location: str) -> Response:
    response = JSONResponse({"location": location})
    response.delete_cookie(CHALLENGE_COOKIE, secure=True, httponly=True)
    return response


@router.post("/login/passkey/options")
def login_options(vault: Vault, site: CurrentSite) -> Response:
    try:
        return _challenge_response(vault.passkeys.start_login(site))
    except LoginError as exc:
        return _refused(exc)


@router.post("/login/passkey")
def login(request: Request, vault: Vault, answer: JsonBody) -> Response:
    challenge_id = request.cookies.get(CHALLENGE_COOKIE, "")
    try:
        identity = vault.passkeys.finish_login(challenge_id, answer)
    except LoginError as exc:
        return _refused(exc)
    response = _done("/ui")
    set_session_cookie(response, vault.sessions.create(identity))
    return response


@router.get("/passkeys")
def passkeys_page(
    request: Request, vault: Vault, session: Session, site: CurrentSite
) -> Response:
    return render(
        request,
        "passkeys.html",
        session=session,
        site=site,
        passkeys=vault.passkeys.of(session.identity),
    )


@router.post("/passkeys/options", dependencies=[Checked])
def add_options(vault: Vault, session: Session, site: CurrentSite) -> Response:
    try:
        return _challenge_response(vault.passkeys.start_adding(session.identity, site))
    except LoginError as exc:
        return _refused(exc)


@router.post("/passkeys", dependencies=[Checked])
def add(request: Request, vault: Vault, session: Session, body: JsonBody) -> Response:
    fields = body if isinstance(body, dict) else {}
    try:
        vault.passkeys.finish_adding(
            request.cookies.get(CHALLENGE_COOKIE, ""),
            session.identity,
            fields.get("name"),
            fields.get("credential"),
        )
    except LoginError as exc:
        return _refused(exc)
    return _done(PAGE)


@router.post("/passkeys/{passkey_id}/delete", dependencies=[Checked])
def remove(passkey_id: str, vault: Vault, session: Session) -> Response:
    vault.passkeys.remove(session.identity, passkey_id)
    return RedirectResponse(PAGE, status_code=303)
