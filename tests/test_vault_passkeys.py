"""Passkeys: added after a GitHub sign-in, then a way to sign in without it."""

import re
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from vault_testkit import BASE_URL, PasskeyDevice, Vault

from appkit_vault.auth.passkeys import CHALLENGE_LIFETIME, MAX_CHALLENGES
from appkit_vault.storage.models import Base, PasskeyRow

pytestmark = pytest.mark.usefixtures("each_store")

POLL = re.compile(r'hx-get="(/ui/login/device/[^"]+)"')
CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
REMOVE = re.compile(r'action="(/ui/passkeys/[0-9a-f]+/delete)"')
BUTTON = "Sign in with a passkey"
LAPTOP = "<strong>Laptop</strong>"


def found(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    assert match is not None, text
    return match[1]


class Browser:
    """One browser; it is signed out until `github_login`."""

    def __init__(self, vault: Vault, base_url: str = BASE_URL) -> None:
        self.vault = vault
        self.client: TestClient = vault.new_client()
        self.client.base_url = base_url
        self.csrf = ""

    def github_login(self) -> Browser:
        poll_url = found(POLL, self.client.post("/ui/login").text)
        self.vault.clock.advance(10)
        done = self.client.get(poll_url)
        assert done.headers.get("HX-Redirect") == "/ui", done.text
        self.csrf = found(CSRF, self.client.get("/ui").text)
        return self

    def post(self, path: str, body: Any = None) -> httpx2.Response:
        return self.client.post(path, json=body, headers={"X-CSRF-Token": self.csrf})

    def register_options(self) -> dict[str, Any]:
        response = self.post("/ui/passkeys/options")
        assert response.status_code == 200, response.text
        return response.json()

    def register(self, device: PasskeyDevice, name: str = "Laptop") -> httpx2.Response:
        credential = device.create(self.register_options())
        return self.post("/ui/passkeys", {"name": name, "credential": credential})

    def login_options(self) -> dict[str, Any]:
        response = self.post("/ui/login/passkey/options")
        assert response.status_code == 200, response.text
        return response.json()

    def passkey_login(self, device: PasskeyDevice) -> httpx2.Response:
        return self.post("/ui/login/passkey", device.get(self.login_options()))

    @property
    def signed_in(self) -> bool:
        return self.client.get("/ui").status_code == 200


@pytest.fixture
def device(vault: Vault) -> PasskeyDevice:
    """A device whose passkey was added after a GitHub sign-in."""
    device = PasskeyDevice()
    assert Browser(vault).github_login().register(device).status_code == 200
    return device


def test_a_registered_passkey_signs_in_without_github(
    vault: Vault, device: PasskeyDevice
) -> None:
    vault.idp.down = True
    browser = Browser(vault)

    response = browser.passkey_login(device)

    assert response.status_code == 200, response.text
    assert browser.signed_in
    assert "github:octocat" in browser.client.get("/ui").text


def test_passkey_session_cookie_is_protected(
    vault: Vault, device: PasskeyDevice
) -> None:
    cookies = Browser(vault).passkey_login(device).headers.get_list("set-cookie")

    session = next(c for c in cookies if c.startswith("__Host-vault_session="))
    assert {"httponly", "secure", "samesite=strict"} <= {
        part.strip().lower() for part in session.split(";")
    }


def test_options_ask_for_a_verified_user_and_a_discoverable_passkey(
    vault: Vault,
) -> None:
    browser = Browser(vault).github_login()

    create, get = browser.register_options(), browser.login_options()

    assert create["rp"]["id"] == get["rpId"] == "localhost"
    assert create["user"]["name"] == create["user"]["displayName"] == "github:octocat"
    assert create["authenticatorSelection"]["userVerification"] == "required"
    assert create["authenticatorSelection"]["residentKey"] == "required"
    assert get["userVerification"] == "required"
    assert "allowCredentials" not in get


def test_known_passkeys_are_excluded_from_registration(
    vault: Vault, device: PasskeyDevice
) -> None:
    options = Browser(vault).github_login().register_options()

    known = [item["id"] for item in options["excludeCredentials"]]
    assert known == [device.get(Browser(vault).login_options())["id"]]


def test_the_same_passkey_cannot_be_added_twice(
    vault: Vault, device: PasskeyDevice
) -> None:
    again = Browser(vault).github_login().register(device)

    assert again.status_code == 400


# --- Refused ----------------------------------------------------------------


@pytest.mark.parametrize("path", ["/ui/passkeys/options", "/ui/passkeys"])
def test_adding_a_passkey_needs_a_session_and_csrf(vault: Vault, path: str) -> None:
    signed_out = Browser(vault).post(path, {})
    without_token = Browser(vault).github_login().client.post(path, json={})

    assert signed_out.status_code == 303
    assert without_token.status_code == 403


def test_unknown_passkey_is_refused(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault)

    response = browser.passkey_login(PasskeyDevice())

    assert response.status_code == 400
    assert not browser.signed_in


def test_wrong_signature_is_refused(vault: Vault, device: PasskeyDevice) -> None:
    forger = PasskeyDevice()
    forger.credential_id = device.credential_id
    browser = Browser(vault)

    assert browser.passkey_login(forger).status_code == 400
    assert not browser.signed_in


@pytest.mark.parametrize(
    ("attribute", "value"),
    [
        ("verified", False),
        ("cross_origin", True),
        ("origin", "https://evil.example"),
        ("origin", "https://localhost:9999"),
        ("origin", "https://sub.localhost:8443"),
    ],
)
def test_response_of_a_wrong_browser_or_page_is_refused(
    vault: Vault, device: PasskeyDevice, attribute: str, value: Any
) -> None:
    other = PasskeyDevice()
    setattr(other, attribute, value)
    setattr(device, attribute, value)
    browser = Browser(vault)

    assert Browser(vault).github_login().register(other).status_code == 400
    assert browser.passkey_login(device).status_code == 400
    assert not browser.signed_in


def test_a_challenge_works_once(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault)
    challenge = browser.login_options()
    cookies = dict(browser.client.cookies)
    answer = device.get(challenge)
    assert browser.post("/ui/login/passkey", answer).status_code == 200

    replay = Browser(vault)
    replay.client.cookies.update(cookies)

    assert replay.post("/ui/login/passkey", answer).status_code == 400
    assert not replay.signed_in


def test_a_challenge_belongs_to_one_browser(
    vault: Vault, device: PasskeyDevice
) -> None:
    answer = device.get(Browser(vault).login_options())
    without_challenge, with_its_own = Browser(vault), Browser(vault)
    with_its_own.login_options()

    assert without_challenge.post("/ui/login/passkey", answer).status_code == 400
    assert with_its_own.post("/ui/login/passkey", answer).status_code == 400


def test_a_challenge_expires(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault)
    answer = device.get(browser.login_options())

    vault.clock.advance(CHALLENGE_LIFETIME)

    assert browser.post("/ui/login/passkey", answer).status_code == 400


def test_a_login_challenge_cannot_add_a_passkey(vault: Vault) -> None:
    browser = Browser(vault).github_login()
    device = PasskeyDevice()
    options = browser.register_options()
    options["challenge"] = browser.login_options()["challenge"]

    response = browser.post(
        "/ui/passkeys", {"name": "x", "credential": device.create(options)}
    )

    assert response.status_code == 400


def test_a_registration_cannot_be_finished_by_another_account(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_principals="github:octocat,github:hubot")
    octocat = Browser(vault).github_login()
    answer = PasskeyDevice().create(octocat.register_options())
    vault.idp.login, vault.idp.user_id = "hubot", 2
    hubot = octocat.github_login()

    response = hubot.post("/ui/passkeys", {"name": "x", "credential": answer})

    assert response.status_code == 400


def test_pending_challenges_are_limited(vault: Vault) -> None:
    browser = Browser(vault)
    for _ in range(MAX_CHALLENGES):
        browser.login_options()

    full = browser.post("/ui/login/passkey/options")
    vault.clock.advance(CHALLENGE_LIFETIME)

    assert full.status_code == 400
    assert browser.login_options()


@pytest.mark.parametrize(
    "body",
    [None, [], "text", {}, {"id": 1}, {"id": "YQ", "rawId": "YQ", "response": {}}],
)
def test_malformed_answers_are_refused(vault: Vault, body: Any) -> None:
    browser = Browser(vault).github_login()

    browser.login_options()
    login = browser.post("/ui/login/passkey", body)
    browser.register_options()
    added = browser.post("/ui/passkeys", {"name": "x", "credential": body})
    browser.register_options()
    bare = browser.post("/ui/passkeys", body)

    assert login.status_code == added.status_code == bare.status_code == 400
    assert login.json()["error"]


def test_body_that_is_not_json_is_refused(vault: Vault) -> None:
    browser = Browser(vault)
    browser.login_options()

    assert browser.client.post("/ui/login/passkey", content=b"{").status_code == 400


def test_a_copied_passkey_is_refused(vault: Vault, device: PasskeyDevice) -> None:
    """A signature counter that does not grow means two copies are in use."""
    device.counter = 5
    assert Browser(vault).passkey_login(device).status_code == 200

    assert Browser(vault).passkey_login(device).status_code == 400
    device.counter = 6
    assert Browser(vault).passkey_login(device).status_code == 200


def test_passkey_of_a_removed_account_is_refused(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_principals="github:octocat")
    device = PasskeyDevice()
    Browser(vault).github_login().register(device)
    restarted = Vault(tmp_path, allowed_principals="github:hubot")
    browser = Browser(restarted)

    response = browser.passkey_login(device)

    assert response.status_code == 403
    assert not browser.signed_in


# --- Host names -------------------------------------------------------------


def test_a_passkey_belongs_to_the_host_name_it_was_made_for(
    vault: Vault, device: PasskeyDevice
) -> None:
    container = "https://host.docker.internal:8443"
    browser = Browser(vault, container)
    device.origin = container

    assert BUTTON not in browser.client.get("/ui/login").text
    assert browser.passkey_login(device).status_code == 400


def test_ip_addresses_offer_no_passkeys(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault, "https://127.0.0.1:8443")

    assert BUTTON not in browser.client.get("/ui/login").text
    assert browser.post("/ui/login/passkey/options").status_code == 400
    page = browser.github_login().client.get("/ui/passkeys").text
    assert browser.post("/ui/passkeys/options").status_code == 400
    assert "data-passkey-add" not in page
    assert "https://localhost" in page


# --- Pages ------------------------------------------------------------------


def test_login_page_offers_passkeys_once_there_is_one(vault: Vault) -> None:
    before = vault.client.get("/ui/login").text
    Browser(vault).github_login().register(PasskeyDevice())
    after = vault.client.get("/ui/login").text

    assert BUTTON not in before
    assert BUTTON in after
    assert "Sign in with GitHub" in after


def test_passkeys_page_lists_and_removes(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault).github_login()
    page = browser.client.get("/ui/passkeys").text

    removed = browser.client.post(
        found(REMOVE, page), data={"csrf_token": browser.csrf}
    )

    assert LAPTOP in page
    assert removed.status_code == 303
    assert LAPTOP not in browser.client.get("/ui/passkeys").text
    assert Browser(vault).passkey_login(device).status_code == 400


def test_removing_needs_csrf(vault: Vault, device: PasskeyDevice) -> None:
    browser = Browser(vault).github_login()
    path = found(REMOVE, browser.client.get("/ui/passkeys").text)

    assert browser.client.post(path).status_code == 403


def test_accounts_see_and_remove_only_their_own_passkeys(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_principals="github:octocat,github:hubot")
    device = PasskeyDevice()
    octocat = Browser(vault).github_login()
    octocat.register(device)
    path = found(REMOVE, octocat.client.get("/ui/passkeys").text)
    vault.idp.login, vault.idp.user_id = "hubot", 2
    hubot = Browser(vault).github_login()

    hubot.client.post(path, data={"csrf_token": hubot.csrf})

    assert LAPTOP not in hubot.client.get("/ui/passkeys").text
    assert Browser(vault).passkey_login(device).status_code == 200


@pytest.mark.parametrize(
    ("name", "shown"),
    [("", "Passkey"), ("  Phone ", "Phone"), ("x" * 100, "x" * 64), (7, "Passkey")],
)
def test_passkey_names(vault: Vault, name: Any, shown: str) -> None:
    browser = Browser(vault).github_login()

    assert browser.register(PasskeyDevice(), name).status_code == 200

    assert f"<strong>{shown}</strong>" in browser.client.get("/ui/passkeys").text


def test_stores_from_before_passkeys_get_the_table(tmp_path: Path) -> None:
    old = Vault(tmp_path)
    with old.app.state.services.secrets._database.session() as session:
        Base.metadata.drop_all(
            session.connection(), [Base.metadata.tables[PasskeyRow.__tablename__]]
        )

    browser = Browser(Vault(tmp_path)).github_login()

    assert browser.register(PasskeyDevice()).status_code == 200
