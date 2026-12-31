"""Login flows, the allowlist and the vault's own tokens."""

from pathlib import Path
from typing import Any

import jwt
import pytest
from vault_testkit import DEVICE_GRANT, Vault, make_settings, stored_bytes

from appkit_vault.auth.identity import AccessPolicy, Allowlist, Identity
from appkit_vault.storage.database import Database

pytestmark = pytest.mark.usefixtures("each_store")


def secrets_status(vault: Vault, token: str) -> int:
    return vault.client.get(
        "/secrets?api-version=7.5", headers={"Authorization": f"Bearer {token}"}
    ).status_code


def refresh(vault: Vault, token: str) -> Any:
    return vault.client.post(
        "/auth/token", data={"grant_type": "refresh_token", "refresh_token": token}
    )


class TestConfiguration:
    def test_github_client_id_is_required(self, tmp_path: Path) -> None:
        with pytest.raises(ValueError, match="VAULT_GITHUB_CLIENT_ID"):
            Vault(tmp_path, github_client_id=None)

    def test_idp_github_is_accepted(self, vault: Vault) -> None:
        response = vault.client.post("/auth/device", data={"idp": "github"})

        assert response.status_code == 200

    def test_other_idp_is_rejected(self, vault: Vault) -> None:
        response = vault.client.post("/auth/device", data={"idp": "microsoft"})

        assert response.status_code == 400
        assert response.json()["error"] == "invalid_request"

    def test_provider_failure(self, vault: Vault) -> None:
        vault.idp.down = True

        response = vault.client.post("/auth/device")

        assert response.status_code == 400
        assert response.json()["error"] == "access_denied"


class TestDeviceFlow:
    def test_pending_slow_down_success(self, vault: Vault) -> None:
        vault.idp.poll_errors = ["authorization_pending", "slow_down"]
        flow = vault.start_device()

        pending = vault.poll(flow["device_code"])
        slow = vault.poll(flow["device_code"])
        done = vault.poll(flow["device_code"])

        assert flow["user_code"] == "WDJB-MJHT"
        assert "upstream" not in flow["device_code"]
        assert pending.json()["error"] == "authorization_pending"
        assert slow.json()["error"] == "slow_down"
        assert done.status_code == 200
        assert done.json()["token_type"] == "Bearer"
        assert done.json()["expires_in"] == 3600

    def test_vault_does_not_poll_upstream_too_often(self, vault: Vault) -> None:
        vault.idp.poll_errors = ["authorization_pending"]
        flow = vault.start_device()
        vault.poll(flow["device_code"])
        calls = len(vault.idp.requests)

        response = vault.client.post(
            "/auth/token",
            data={"grant_type": DEVICE_GRANT, "device_code": flow["device_code"]},
        )

        assert response.json()["error"] == "authorization_pending"
        assert len(vault.idp.requests) == calls

    @pytest.mark.parametrize(
        ("upstream", "error"),
        [
            ("expired_token", "expired_token"),
            ("access_denied", "access_denied"),
            ("authorization_declined", "access_denied"),
        ],
    )
    def test_terminal_errors(self, vault: Vault, upstream: str, error: str) -> None:
        vault.idp.poll_errors = [upstream]
        flow = vault.start_device()

        first = vault.poll(flow["device_code"])
        again = vault.poll(flow["device_code"])

        assert first.json()["error"] == error
        assert again.json()["error"] == "expired_token"

    def test_flow_expires(self, vault: Vault) -> None:
        flow = vault.start_device()
        vault.clock.advance(1000)

        assert vault.poll(flow["device_code"]).json()["error"] == "expired_token"

    def test_flow_is_single_use(self, vault: Vault) -> None:
        flow = vault.start_device()
        assert vault.poll(flow["device_code"]).status_code == 200

        assert vault.poll(flow["device_code"]).json()["error"] == "expired_token"

    def test_unsupported_grant(self, vault: Vault) -> None:
        response = vault.client.post("/auth/token", data={"grant_type": "password"})

        assert response.json()["error"] == "unsupported_grant_type"


class TestDeviceLifetime:
    def test_reports_the_lifetime_github_granted(self, vault: Vault) -> None:
        vault.idp.expires_in = 600

        assert vault.start_device()["expires_in"] == 600

    def test_never_longer_than_the_vault_allows(self, vault: Vault) -> None:
        vault.idp.expires_in = 3600

        assert vault.start_device()["expires_in"] == 900


class TestAllowlist:
    def test_allowed(self, tmp_path: Path) -> None:
        vault = Vault(tmp_path, allowed_principals="github:OctoCat")

        assert "access_token" in vault.login()

    def test_denied(self, tmp_path: Path) -> None:
        vault = Vault(tmp_path, allowed_principals="github:someone-else")

        response = vault.poll(vault.start_device()["device_code"])

        assert response.status_code == 403
        assert response.json()["error"] == "access_denied"
        assert "not allowed" in response.json()["error_description"]

    def test_only_basic_scopes(self, vault: Vault) -> None:
        vault.start_device()

        assert vault.idp.requests[-1][1]["scope"] == "read:user user:email"

    def test_first_login_becomes_owner(self, vault: Vault) -> None:
        vault.login()

        vault.idp.user_id = 1
        other = vault.poll(vault.start_device()["device_code"])

        assert other.status_code == 403

    def test_owner_survives_restart(self, tmp_path: Path) -> None:
        Vault(tmp_path).login()
        restarted = Vault(tmp_path)
        restarted.idp.user_id = 1

        response = restarted.poll(restarted.start_device()["device_code"])

        assert response.status_code == 403

    def test_lost_allowlist_does_not_open_the_vault(self, tmp_path: Path) -> None:
        Vault(tmp_path, allowed_principals="github:octocat").login()
        unrestricted = Vault(tmp_path)

        unrestricted.idp.user_id = 1
        stranger = unrestricted.poll(unrestricted.start_device()["device_code"])

        assert stranger.status_code == 403

    def test_first_allowed_login_stays_owner(self, tmp_path: Path) -> None:
        Vault(tmp_path, allowed_principals="github:octocat").login()

        assert "access_token" in Vault(tmp_path).login()

    def test_freed_login_cannot_be_taken_over(self, tmp_path: Path) -> None:
        vault = Vault(tmp_path, allowed_principals="github:octocat")
        vault.login()

        # GitHub frees a renamed or deleted name; a new account registers it.
        vault.idp.user_id = 999999
        squatter = vault.poll(vault.start_device()["device_code"])

        assert squatter.status_code == 403
        assert "not allowed" in squatter.json()["error_description"]

    def test_pinned_account_keeps_working(self, tmp_path: Path) -> None:
        Vault(tmp_path, allowed_principals="github:octocat").login()

        again = Vault(tmp_path, allowed_principals="github:octocat")

        assert "access_token" in again.login()

    def test_each_allowed_name_has_its_own_account(self, tmp_path: Path) -> None:
        vault = Vault(tmp_path, allowed_principals="github:octocat,github:hubot")
        vault.login()

        vault.idp.login, vault.idp.user_id = "hubot", 1

        assert "access_token" in vault.login()

    def test_another_account_under_a_pinned_name_is_not_allowed(
        self, tmp_path: Path
    ) -> None:
        policy = AccessPolicy(
            Allowlist.parse("github:octocat"),
            Database(make_settings(tmp_path).database_source),
        )

        assert policy.admit(Identity("github", "583231", "octocat")) is True
        assert policy.is_allowed(Identity("github", "583231", "octocat")) is True
        assert policy.is_allowed(Identity("github", "999999", "octocat")) is False

    @pytest.mark.parametrize(
        "principal", ["google:me", "microsoft:ada@contoso.com", "github-org:acme"]
    )
    def test_bad_principal_is_a_config_error(
        self, tmp_path: Path, principal: str
    ) -> None:
        with pytest.raises(ValueError, match="VAULT_ALLOWED_PRINCIPALS"):
            Vault(tmp_path, allowed_principals=principal)


class TestTokens:
    def test_access_token_claims(self, vault: Vault) -> None:
        token = vault.login()["access_token"]

        claims = jwt.decode(token, options={"verify_signature": False})

        assert claims["aud"] == "https://vault.azure.net"
        assert claims["sub"] == "github:583231"
        assert claims["exp"] - claims["iat"] == 3600

    def test_whoami(self, vault: Vault) -> None:
        response = vault.client.get("/auth/whoami", headers=vault.auth_header())

        assert response.json()["principal"] == "github:octocat"
        assert vault.client.get("/auth/whoami").status_code == 401

    def test_expired_token(self, vault: Vault) -> None:
        token = vault.login()["access_token"]
        vault.clock.advance(3601)

        assert secrets_status(vault, token) == 401

    def test_tampered_and_foreign_tokens(self, vault: Vault) -> None:
        token = vault.login()["access_token"]
        claims = jwt.decode(token, options={"verify_signature": False})
        foreign = jwt.encode(claims, "x" * 32, algorithm="HS256")
        unsigned = jwt.encode(claims, "", algorithm="none")

        assert secrets_status(vault, token) == 200
        assert secrets_status(vault, token[:-2] + "aa") == 401
        assert secrets_status(vault, foreign) == 401
        assert secrets_status(vault, unsigned) == 401

    def test_refresh_rotates(self, vault: Vault) -> None:
        first = vault.login()

        second = refresh(vault, first["refresh_token"])

        assert second.status_code == 200
        assert second.json()["refresh_token"] != first["refresh_token"]
        assert secrets_status(vault, second.json()["access_token"]) == 200

    def test_reused_refresh_token_revokes_the_login(self, vault: Vault) -> None:
        first = vault.login()
        second = refresh(vault, first["refresh_token"]).json()

        reused = refresh(vault, first["refresh_token"])

        assert reused.json()["error"] == "invalid_grant"
        assert refresh(vault, second["refresh_token"]).status_code == 400
        assert secrets_status(vault, second["access_token"]) == 401

    def test_refresh_expires(self, vault: Vault) -> None:
        tokens = vault.login()
        vault.clock.advance(31 * 86400)

        assert refresh(vault, tokens["refresh_token"]).status_code == 400

    def test_revoke(self, vault: Vault) -> None:
        tokens = vault.login()

        response = vault.client.post(
            "/auth/revoke", data={"token": tokens["refresh_token"]}
        )

        assert response.status_code == 200
        assert secrets_status(vault, tokens["access_token"]) == 401
        assert refresh(vault, tokens["refresh_token"]).status_code == 400

    def test_removed_from_allowlist(self, tmp_path: Path) -> None:
        vault = Vault(tmp_path, allowed_principals="github:octocat")
        tokens = vault.login()

        restricted = Vault(tmp_path, allowed_principals="github:someone")

        assert secrets_status(restricted, tokens["access_token"]) == 401
        assert refresh(restricted, tokens["refresh_token"]).status_code == 400

    def test_refresh_tokens_are_stored_hashed(
        self, vault: Vault, tmp_path: Path
    ) -> None:
        token = vault.login()["refresh_token"]

        stored = stored_bytes(make_settings(tmp_path))

        assert token.encode() not in stored
        assert b"gho_upstream_token" not in stored


def test_identity_from_older_rows() -> None:
    stored = {
        "idp": "github",
        "subject": "583231",
        "login": "octocat",
        "email": "",
        "tenant": "",
        "orgs": ["acme"],
    }

    identity = Identity.from_dict(stored)

    assert identity.key == "github:583231"
    assert identity.to_dict() == {
        "idp": "github",
        "subject": "583231",
        "login": "octocat",
        "email": "",
    }
