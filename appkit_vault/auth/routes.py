"""`/auth/*`: device code logins of the CLI, tokens and logout."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from appkit_vault.auth.providers import DEVICE_GRANT, DeniedError, LoginError
from appkit_vault.auth.tokens import InvalidTokenError, TokenPair
from appkit_vault.context import Services, services
from appkit_vault.http import Form

router = APIRouter(prefix="/auth")
Vault = Annotated[Services, Depends(services)]


def oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return JSONResponse(
        {"error": error, "error_description": description}, status_code=status
    )


def login_error(exc: LoginError) -> JSONResponse:
    status = 403 if isinstance(exc, DeniedError) else 400
    return oauth_error(exc.error, exc.description, status)


def _token_response(pair: TokenPair) -> dict[str, Any]:
    return {
        "access_token": pair.access_token,
        "refresh_token": pair.refresh_token,
        "token_type": "Bearer",
        "expires_in": pair.expires_in,
        "principal": pair.principal,
    }


@router.post("/device")
def start_device(vault: Vault, form: Form) -> Response:
    # `idp` is optional; older clients send `github`.
    if form.get("idp", "github") != "github":
        return oauth_error("invalid_request", "Only GitHub sign-in is supported.")
    try:
        flow = vault.logins.start_device("cli")
    except LoginError as exc:
        return oauth_error(exc.error, exc.description)
    return JSONResponse(
        {
            "device_code": flow.id,
            "user_code": flow.user_code,
            "verification_uri": flow.verification_uri,
            "expires_in": 900,
            "interval": max(flow.interval, 1),
        }
    )


@router.post("/token")
def token(vault: Vault, form: Form) -> Response:
    match form.get("grant_type"):
        case "refresh_token":
            try:
                pair = vault.tokens.refresh(form.get("refresh_token", ""))
            except InvalidTokenError as exc:
                return oauth_error("invalid_grant", str(exc))
        case grant if grant == DEVICE_GRANT:
            try:
                identity = vault.logins.poll(form.get("device_code", ""), "cli")
            except LoginError as exc:
                return login_error(exc)
            pair = vault.tokens.issue(identity)
        case _:
            return oauth_error("unsupported_grant_type", "Unknown grant type.")
    return JSONResponse(_token_response(pair))


@router.post("/revoke")
def revoke(vault: Vault, form: Form) -> dict[str, str]:
    vault.tokens.revoke(form.get("token", ""))
    return {}


@router.get("/whoami")
def whoami(request: Request, vault: Vault) -> Response:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    try:
        if scheme.lower() != "bearer":
            raise InvalidTokenError("Not logged in.")
        identity = vault.tokens.verify(value)
    except InvalidTokenError as exc:
        return oauth_error("invalid_token", str(exc), 401)
    return JSONResponse({"principal": identity.principal, "email": identity.email})
