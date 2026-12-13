"""The Key Vault error envelope; the SDK maps exceptions from status and code."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from appkit_vault.http import BodyTooLargeError
from appkit_vault.storage import secrets
from appkit_vault.ui.pages import render


class KeyVaultError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        inner: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.inner = inner
        self.headers = headers

    def response(self) -> JSONResponse:
        error: dict[str, object] = {"code": self.code, "message": self.message}
        if self.inner:
            error["innererror"] = {"code": self.inner}
        return JSONResponse(
            {"error": error}, status_code=self.status, headers=self.headers
        )


def bad_parameter(message: str) -> KeyVaultError:
    return KeyVaultError(400, "BadParameter", message)


def _translate(exc: Exception) -> KeyVaultError:
    match exc:
        case KeyVaultError():
            return exc
        case secrets.NotFoundError():
            return KeyVaultError(404, "SecretNotFound", str(exc))
        case secrets.DeletedConflictError():
            return KeyVaultError(
                409, "Conflict", str(exc), inner="ObjectIsDeletedButRecoverable"
            )
        case secrets.DisabledError():
            return KeyVaultError(403, "Forbidden", str(exc), inner="SecretDisabled")
        case BodyTooLargeError():
            return bad_parameter("The request body is too large.")
    return bad_parameter(str(exc))


def register_error_handlers(app: FastAPI) -> None:
    async def handle(request: Request, exc: Exception) -> Response:
        error = _translate(exc)
        if request.url.path.startswith("/ui"):
            return render(request, "message.html", error.status, message=error.message)
        return error.response()

    for kind in (KeyVaultError, secrets.SecretError, BodyTooLargeError):
        app.add_exception_handler(kind, handle)
