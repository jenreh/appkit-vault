"""Device code logins in progress, kept in memory."""

import secrets
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from appkit_vault.auth.identity import AccessPolicy, Identity
from appkit_vault.auth.providers import (
    DeniedError,
    ExpiredError,
    GitHubProvider,
    LoginError,
    PendingError,
    SlowDownError,
)

FLOW_LIFETIME = 900
MAX_FLOWS = 100
POLL_INTERVAL = 5

Audience = Literal["cli", "ui"]


@dataclass
class Flow:
    id: str
    audience: Audience
    expires: float
    user_code: str
    verification_uri: str
    upstream_code: str
    interval: int = POLL_INTERVAL
    next_poll: float = 0
    binding: str = ""


class LoginService:
    def __init__(
        self,
        provider: GitHubProvider,
        access: AccessPolicy,
        clock: Callable[[], float],
    ) -> None:
        self._provider = provider
        self._access = access
        self._clock = clock
        self._flows: dict[str, Flow] = {}
        self._lock = threading.RLock()

    def start_device(self, audience: Audience) -> Flow:
        upstream = self._provider.start_device()
        flow = Flow(
            id=secrets.token_urlsafe(32),
            audience=audience,
            expires=self._clock() + min(upstream.expires_in, FLOW_LIFETIME),
            user_code=upstream.user_code,
            verification_uri=upstream.verification_uri,
            upstream_code=upstream.device_code,
            interval=upstream.interval,
        )
        with self._lock:
            self._drop_expired()
            while len(self._flows) >= MAX_FLOWS:
                del self._flows[next(iter(self._flows))]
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
        with self._lock:
            self._drop_expired()
            flow = self._flows.get(flow_id)
            if flow is None or flow.audience != audience:
                raise ExpiredError("The code has expired; start the login again.")
            try:
                identity = self._result(flow)
            except PendingError, SlowDownError:
                raise
            except LoginError:
                del self._flows[flow_id]
                raise
            del self._flows[flow_id]
            return identity

    def _result(self, flow: Flow) -> Identity:
        if self._clock() < flow.next_poll:
            raise PendingError("Waiting for the sign-in to finish.")
        flow.next_poll = self._clock() + flow.interval
        try:
            identity = self._provider.poll_device(flow.upstream_code)
        except SlowDownError:
            flow.interval += POLL_INTERVAL
            flow.next_poll = self._clock() + flow.interval
            raise
        if not self._access.admit(identity):
            raise DeniedError(f"{identity.principal} is not allowed to use this vault.")
        return identity

    def _drop_expired(self) -> None:
        now = self._clock()
        for key in [key for key, flow in self._flows.items() if flow.expires <= now]:
            del self._flows[key]
