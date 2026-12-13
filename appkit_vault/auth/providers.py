"""GitHub device flow client.

The GitHub token is used for the identity check only and then dropped.
"""

import logging
from dataclasses import dataclass
from typing import Any

import httpx2

from appkit_vault.auth.identity import Identity

logger = logging.getLogger(__name__)

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
_JSON = {"Accept": "application/json"}


class LoginError(Exception):
    """An OAuth error to hand back to the client."""

    error = "access_denied"

    def __init__(self, description: str, error: str | None = None) -> None:
        super().__init__(description)
        self.description = description
        self.error = error or self.error


class PendingError(LoginError):
    error = "authorization_pending"


class SlowDownError(LoginError):
    error = "slow_down"


class ExpiredError(LoginError):
    error = "expired_token"


class DeniedError(LoginError):
    error = "access_denied"


@dataclass(frozen=True)
class DeviceStart:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int


def _request(http: httpx2.Client, method: str, url: str, **kwargs: Any) -> Any:
    try:
        response = http.request(method, url, **kwargs)
        data = response.json()
    except (httpx2.HTTPError, ValueError) as exc:
        logger.warning("GitHub request failed: %s", type(exc).__name__)
        raise DeniedError("GitHub cannot be reached.") from exc
    if response.is_error and not (isinstance(data, dict) and "error" in data):
        logger.warning("GitHub answered %d", response.status_code)
        raise DeniedError("GitHub rejected the request.")
    return data


def _check_error(data: dict[str, Any]) -> None:
    error = data.get("error")
    if not error:
        return
    match error:
        case "authorization_pending":
            raise PendingError("Waiting for the sign-in to finish.")
        case "slow_down":
            raise SlowDownError("Polling too fast.")
        case "expired_token" | "bad_verification_code":
            raise ExpiredError("The code has expired; start the login again.")
        case "access_denied" | "authorization_declined":
            raise DeniedError("The sign-in was cancelled.")
    logger.warning("GitHub error: %s", str(error)[:64])
    raise DeniedError(f"GitHub reported '{str(error)[:64]}'.")


class GitHubProvider:
    name = "github"
    _DEVICE_URL = "https://github.com/login/device/code"
    _TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105
    _API = "https://api.github.com"
    _SCOPE = "read:user user:email"

    def __init__(self, client_id: str, http: httpx2.Client) -> None:
        self._client_id = client_id
        self._http = http

    def start_device(self) -> DeviceStart:
        fields = {"client_id": self._client_id, "scope": self._SCOPE}
        data = _request(
            self._http, "POST", self._DEVICE_URL, data=fields, headers=_JSON
        )
        _check_error(data)
        try:
            return DeviceStart(
                device_code=data["device_code"],
                user_code=data["user_code"],
                verification_uri=data["verification_uri"],
                expires_in=int(data["expires_in"]),
                interval=int(data.get("interval", 5)),
            )
        except (KeyError, TypeError) as exc:
            raise DeniedError("Unexpected answer from GitHub.") from exc

    def poll_device(self, device_code: str) -> Identity:
        data = _request(
            self._http,
            "POST",
            self._TOKEN_URL,
            data={
                "client_id": self._client_id,
                "device_code": device_code,
                "grant_type": DEVICE_GRANT,
            },
            headers=_JSON,
        )
        _check_error(data)
        token = data.get("access_token")
        if not token:
            raise DeniedError("GitHub returned no token.")
        return self._identity(token)

    def _get(self, path: str, token: str) -> Any:
        headers = {**_JSON, "Authorization": f"Bearer {token}"}
        return _request(self._http, "GET", f"{self._API}{path}", headers=headers)

    def _identity(self, token: str) -> Identity:
        user = self._get("/user", token)
        if not isinstance(user, dict) or not user.get("id") or not user.get("login"):
            raise DeniedError("GitHub returned no account.")
        emails = self._get("/user/emails", token)
        email = next(
            (
                item["email"]
                for item in emails
                if isinstance(item, dict)
                and item.get("primary")
                and item.get("verified")
            ),
            "",
        )
        return Identity(
            idp=self.name,
            subject=str(user["id"]),
            login=user["login"],
            email=email.lower(),
        )
