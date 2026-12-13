"""Rendering, the session cookie and the CSRF check of the web interface."""

import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from appkit_vault.auth.sessions import IDLE_TIMEOUT, UiSession
from appkit_vault.context import Services, services
from appkit_vault.http import Form

SESSION_COOKIE = "__Host-vault_session"
STATIC_DIR = Path(__file__).parent / "static"
LOGIN_PATH = "/ui/login"


def format_time(stamp: int | None, pattern: str = "%Y-%m-%d %H:%M") -> str:
    if stamp is None:
        return ""
    return datetime.fromtimestamp(stamp, UTC).strftime(pattern)


templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
templates.env.filters["time"] = format_time


class LoginRequiredError(Exception):
    pass


class CsrfError(Exception):
    pass


def render(
    request: Request, template: str, status_code: int = 200, **context: Any
) -> Response:
    return templates.TemplateResponse(
        request, template, context, status_code=status_code
    )


def set_session_cookie(response: Response, session_id: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=IDLE_TIMEOUT * 3,
        secure=True,
        httponly=True,
        samesite="strict",
    )


def require_session(
    request: Request, vault: Annotated[Services, Depends(services)]
) -> UiSession:
    session = vault.sessions.resolve(request.cookies.get(SESSION_COOKIE))
    if session is None:
        raise LoginRequiredError
    return session


Session = Annotated[UiSession, Depends(require_session)]


def require_csrf(request: Request, session: Session, form: Form) -> dict[str, str]:
    """The submitted form, once its CSRF token matched the session."""
    token = request.headers.get("x-csrf-token") or form.get("csrf_token", "")
    if not secrets.compare_digest(token.encode(), session.csrf.encode()):
        raise CsrfError
    return form


CheckedForm = Annotated[dict[str, str], Depends(require_csrf)]


def error_page(request: Request, status_code: int, message: str) -> Response:
    return render(request, "message.html", status_code, message=message)


def register_ui_handlers(app: FastAPI) -> None:
    async def to_login(request: Request, _exc: Exception) -> Response:
        if "hx-request" in request.headers:
            # htmx would swap a redirected login page into the current one.
            return Response(status_code=204, headers={"HX-Redirect": LOGIN_PATH})
        return RedirectResponse(LOGIN_PATH, status_code=303)

    async def csrf_failed(request: Request, _exc: Exception) -> Response:
        return render(
            request, "message.html", 403, message="The form has expired; reload."
        )

    app.add_exception_handler(LoginRequiredError, to_login)
    app.add_exception_handler(CsrfError, csrf_failed)
