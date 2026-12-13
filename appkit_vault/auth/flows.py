"""Device code logins in progress, kept in memory."""

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from appkit_vault.auth.identity import AccessPolicy, Identity
from appkit_vault.auth.providers import (
    DeniedError,
    DeviceStart,
    ExpiredError,
    LoginError,
    PendingError,
    SlowDownError,
)

FLOW_LIFETIME = 900
MAX_FLOWS = 100
POLL_INTERVAL = 5

Audience = Literal["cli", "ui"]


class TooManyLoginsError(LoginError):
    error = "temporarily_unavailable"


class DeviceProvider(Protocol):
    def start_device(self) -> DeviceStart: ...

    def poll_device(self, device_code: str) -> Identity: ...


@dataclass
class Flow:
    id: str
    audience: Audience
    lifetime: int
    expires: float
    user_code: str
    verification_uri: str
    upstream_code: str
    interval: int = POLL_INTERVAL
    next_poll: float = 0
    binding: str = ""


class LoginService:
    """The lock guards the flow table only; GitHub is never called under it."""

    def __init__(
        self,
        provider: DeviceProvider,
        access: AccessPolicy,
        clock: Callable[[], float],
        *,
        max_flows: int = MAX_FLOWS,
    ) -> None:
        self._provider = provider
        self._access = access
        self._clock = clock
        self._max_flows = max_flows
        self._flows: dict[str, Flow] = {}
        self._lock = threading.Lock()

    def start_device(self, audience: Audience) -> Flow:
        """A new login; refused while too many are pending, so none is pushed out."""
        self._require_room()
        upstream = self._provider.start_device()
        lifetime = min(upstream.expires_in, FLOW_LIFETIME)
        flow = Flow(
            id=secrets.token_urlsafe(32),
            audience=audience,
            lifetime=lifetime,
            expires=self._clock() + lifetime,
            user_code=upstream.user_code,
            verification_uri=upstream.verification_uri,
            upstream_code=upstream.device_code,
            interval=upstream.interval,
        )
        with self._lock:
            self._flows[flow.id] = flow
        return flow

    def require_binding(self, flow_id: str, binding: str) -> None:
        """Only the browser that started a UI login may collect it."""
        with self._lock:
            flow = self._flows.get(flow_id)
        if flow is None or not secrets.compare_digest(flow.binding, binding):
            raise ExpiredError("The code has expired; start the login again.")

    def poll(self, flow_id: str, audience: Audience) -> Identity:
        """The identity of a finished flow, which is then used up."""
        flow = self._due(flow_id, audience)
        try:
            identity = self._provider.poll_device(flow.upstream_code)
        except PendingError:
            raise
        except SlowDownError:
            self._slow_down(flow)
            raise
        except LoginError:
            self._forget(flow_id)
            raise
        self._forget(flow_id)
        if not self._access.admit(identity):
            raise DeniedError(f"{identity.principal} is not allowed to use this vault.")
        return identity

    def _require_room(self) -> None:
        with self._lock:
            self._drop_expired()
            if len(self._flows) >= self._max_flows:
                raise TooManyLoginsError(
                    "Too many logins in progress; try again in a few minutes."
                )

    def _due(self, flow_id: str, audience: Audience) -> Flow:
        """The flow, once it may ask GitHub again; books the next poll."""
        with self._lock:
            self._drop_expired()
            flow = self._flows.get(flow_id)
            if flow is None or flow.audience != audience:
                raise ExpiredError("The code has expired; start the login again.")
            now = self._clock()
            if now < flow.next_poll:
                raise PendingError("Waiting for the sign-in to finish.")
            flow.next_poll = now + flow.interval
            return flow

    def _slow_down(self, flow: Flow) -> None:
        with self._lock:
            flow.interval += POLL_INTERVAL
            flow.next_poll = self._clock() + flow.interval

    def _forget(self, flow_id: str) -> None:
        with self._lock:
            self._flows.pop(flow_id, None)

    def _drop_expired(self) -> None:
        now = self._clock()
        for key in [key for key, flow in self._flows.items() if flow.expires <= now]:
            del self._flows[key]
