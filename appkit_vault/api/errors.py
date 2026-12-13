"""The Key Vault error envelope; the SDK maps exceptions from status and code."""

from fastapi.responses import JSONResponse

from appkit_vault.http import BodyTooLargeError
from appkit_vault.storage import secrets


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


def translate(exc: Exception) -> KeyVaultError:
    """Status, code and message of an error, for the API and the web interface."""
    match exc:
        case KeyVaultError():
            return exc
        case secrets.NotFoundError():
            return KeyVaultError(404, "SecretNotFound", str(exc))
        case secrets.DeletedConflictError():
            return KeyVaultError(
                409, "Conflict", str(exc), inner="ObjectIsDeletedButRecoverable"
            )
        case secrets.AlreadyExistsError():
            return KeyVaultError(409, "Conflict", str(exc))
        case secrets.DisabledError():
            return KeyVaultError(403, "Forbidden", str(exc), inner="SecretDisabled")
        case BodyTooLargeError():
            return bad_parameter("The request body is too large.")
    return bad_parameter(str(exc))


# What `translate` understands; the app registers one handler for all of them.
HANDLED_ERRORS = (KeyVaultError, secrets.SecretError, BodyTooLargeError)
