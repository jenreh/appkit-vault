"""The services of one app instance, reachable from every route."""

from dataclasses import dataclass

from fastapi import Request

from appkit_vault.auth.flows import LoginService
from appkit_vault.auth.passkeys import Passkeys
from appkit_vault.auth.sessions import UiSessions
from appkit_vault.auth.tokens import TokenService
from appkit_vault.storage.secrets import SecretService


@dataclass(frozen=True)
class Services:
    secrets: SecretService
    logins: LoginService
    tokens: TokenService
    sessions: UiSessions
    passkeys: Passkeys


def services(request: Request) -> Services:
    return request.app.state.services
