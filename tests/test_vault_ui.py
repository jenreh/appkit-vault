"""The portal-style web UI."""

import re
from pathlib import Path
from typing import Any

import pytest
from vault_testkit import Vault

pytestmark = pytest.mark.usefixtures("each_store")

POLL = re.compile(r'hx-get="(/ui/login/device/[^"]+)"')


def found(pattern: re.Pattern[str], text: str) -> re.Match[str]:
    match = pattern.search(text)
    assert match is not None, text
    return match


CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')
VALUE = "ui-secret-value-123"


class Ui:
    """A signed-in browser."""

    def __init__(self, vault: Vault) -> None:
        self.vault = vault
        self.client = vault.new_client()
        page = self.client.post("/ui/login")
        poll_url = found(POLL, page.text)[1]
        vault.clock.advance(10)
        done = self.client.get(poll_url)
        assert done.headers.get("HX-Redirect") == "/ui", done.text
        self.csrf = found(CSRF, self.client.get("/ui").text).group(1)

    def get(self, path: str) -> Any:
        return self.client.get(path)

    def post(self, path: str, data: dict[str, str] | None = None) -> Any:
        return self.client.post(path, data={"csrf_token": self.csrf, **(data or {})})

    def create(self, name: str, value: str = VALUE, **fields: str) -> Any:
        return self.post(
            "/ui/secrets", {"name": name, "value": value, "enabled": "on", **fields}
        )

    def version(self, name: str) -> str:
        page = self.get(f"/ui/secrets/{name}").text
        pattern = re.compile(rf"/ui/secrets/{name}/versions/([0-9a-f]{{32}})")
        return found(pattern, page)[1]


@pytest.fixture
def ui(vault: Vault) -> Ui:
    return Ui(vault)


@pytest.mark.parametrize(
    "path", ["/ui", "/ui/new", "/ui/secrets/a", "/ui/deleted", "/ui/secrets/a/new"]
)
def test_unauthenticated_redirects_to_login(vault: Vault, path: str) -> None:
    response = vault.client.get(path)

    assert response.status_code == 303
    assert response.headers["location"] == "/ui/login"


def test_login_page(vault: Vault) -> None:
    page = vault.client.get("/ui/login")

    assert "Sign in with GitHub" in page.text
    assert "Microsoft" not in page.text
    assert "script-src" not in page.headers["Content-Security-Policy"]


def test_session_cookie_flags(vault: Vault) -> None:
    ui = Ui(vault)
    cookie = next(c for c in ui.client.cookies.jar if c.name == "__Host-vault_session")

    assert cookie.secure
    assert cookie.has_nonstandard_attr("HttpOnly")
    assert (cookie.get_nonstandard_attr("SameSite") or "").lower() == "strict"


def test_denied_login(tmp_path: Path) -> None:
    vault = Vault(tmp_path, allowed_principals="github:nobody")
    page = vault.client.post("/ui/login")
    vault.clock.advance(10)

    status = vault.client.get(found(POLL, page.text)[1])

    assert "not allowed" in status.text
    assert "HX-Redirect" not in status.headers
    assert vault.client.get("/ui").status_code == 303


def test_login_shows_provider_errors(vault: Vault) -> None:
    vault.idp.down = True

    page = vault.client.post("/ui/login")

    assert page.status_code == 400


def test_device_flow_login(vault: Vault) -> None:
    vault.idp.poll_errors = ["authorization_pending"]

    page = vault.client.post("/ui/login")
    poll_url = found(POLL, page.text)[1]
    vault.clock.advance(10)
    waiting = vault.client.get(poll_url)
    vault.clock.advance(10)
    done = vault.client.get(poll_url)

    assert "WDJB-MJHT" in page.text
    assert "only if you started" in page.text
    assert "https://github.com/login/device" in page.text
    assert waiting.status_code == 200
    assert "HX-Redirect" not in waiting.headers
    assert done.headers["HX-Redirect"] == "/ui"
    assert vault.client.get("/ui").status_code == 200


def test_device_poll_belongs_to_one_browser(vault: Vault) -> None:
    page = vault.client.post("/ui/login")
    poll_url = found(POLL, page.text)[1]
    vault.clock.advance(10)

    stolen = vault.new_client().get(poll_url)

    assert "HX-Redirect" not in stolen.headers


ADD_LINK = re.compile(
    r'<header class="bar">.*<a [^>]*href="/ui/new"[^>]*>.*Add secret.*</header>', re.S
)


@pytest.mark.parametrize("path", ["/ui", "/ui/deleted", "/ui/new"])
def test_add_secret_is_in_the_menu_bar(ui: Ui, path: str) -> None:
    page = ui.get(path).text

    assert ADD_LINK.search(page), page
    assert page.count('href="/ui/new"') == 1


def test_signed_out_menu_bar_has_no_add_secret(vault: Vault) -> None:
    assert "/ui/new" not in vault.client.get("/ui/login").text


def test_list_search_sort_without_paging_or_values(ui: Ui) -> None:
    for index in range(30):
        ui.create(f"secret-{index:02}")

    listed = ui.get("/ui")
    found = ui.get("/ui?q=secret-07")
    reverse = ui.get("/ui?sort=name&order=desc")

    assert "secret-00" in listed.text
    assert "secret-29" in listed.text
    assert 'class="pager"' not in listed.text
    assert "secret-07" in found.text
    assert "secret-08" not in found.text
    assert reverse.text.index("secret-29") < reverse.text.index("secret-20")
    assert ui.get("/ui?sort=updated").status_code == 200
    assert VALUE not in listed.text + found.text


SEARCH_FORM = re.compile(r'<form [^>]*class="search"[^>]*>.*?</form>', re.S)


def test_list_search_runs_while_typing_and_can_be_cleared(ui: Ui) -> None:
    page = ui.get("/ui").text
    form = found(SEARCH_FORM, page).group(0)

    assert 'hx-get="/ui"' in form
    assert 'hx-select="#secrets-table"' in form
    assert 'hx-target="#secrets-table"' in form
    assert 'hx-trigger="input changed delay:300ms, submit"' in form
    assert 'minlength="2"' in form
    assert re.search(r'<button type="button"[^>]*data-clear[^>]*>', form), form
    assert 'id="secrets-table"' in page


def test_create_show_and_copy(ui: Ui) -> None:
    created = ui.create("api-key", content_type="text", tags="env=dev", expires="")
    version = ui.version("api-key")
    detail = ui.get("/ui/secrets/api-key")

    revealed = ui.post(f"/ui/secrets/api-key/versions/{version}/reveal")
    copied = ui.post(f"/ui/secrets/api-key/versions/{version}/value")

    assert created.status_code == 303
    assert VALUE not in detail.text
    assert VALUE in revealed.text
    assert revealed.headers["Cache-Control"] == "no-store"
    assert copied.json() == {"value": VALUE}


def test_reveal_needs_session_and_csrf(vault: Vault, ui: Ui) -> None:
    ui.create("a")
    url = f"/ui/secrets/a/versions/{ui.version('a')}/reveal"

    anonymous = vault.new_client().post(url, data={"csrf_token": ui.csrf})
    no_token = ui.client.post(url)
    wrong = ui.client.post(url, data={"csrf_token": "wrong"})
    by_header = ui.client.post(url, headers={"X-CSRF-Token": ui.csrf})

    assert anonymous.status_code == 303
    assert no_token.status_code == wrong.status_code == 403
    assert VALUE not in no_token.text + wrong.text + anonymous.text
    assert by_header.status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/ui/secrets",
        "/ui/secrets/a/new",
        "/ui/secrets/a/delete",
        "/ui/deleted/a/recover",
        "/ui/deleted/a/purge",
        "/ui/logout",
    ],
)
def test_writes_need_csrf(ui: Ui, path: str) -> None:
    ui.create("a")

    response = ui.client.post(path, data={"name": "b", "value": "v"})

    assert response.status_code == 403


def test_new_version_and_edit_properties(ui: Ui) -> None:
    ui.create("a", "one")
    old = ui.version("a")
    ui.post("/ui/secrets/a/new", {"value": "two", "enabled": "on"})
    detail = ui.get("/ui/secrets/a").text

    edit = ui.post(
        f"/ui/secrets/a/versions/{old}",
        {
            "content_type": "json",
            "activates": "2030-01-01",
            "expires": "2031-01-01",
            "tags": "team=core",
        },
    )
    after = ui.get("/ui/secrets/a").text

    assert detail.count("data-version-row") == 2
    assert "data-version-meta" not in detail
    assert edit.status_code == 303
    assert after.count("data-version-meta") == 1
    assert "team=core" in after
    assert "json" in after
    assert "2031-01-01" in after
    assert "Disabled" in after
    assert ui.get(f"/ui/secrets/a/versions/{old}/edit").status_code == 200


def test_invalid_input_shows_inline_errors(ui: Ui) -> None:
    ui.create("a")

    bad_name = ui.create("bad_name")
    no_value = ui.create("b", "")
    bad_date = ui.create("c", expires="soon")
    bad_tags = ui.create("d", tags="novalue")
    duplicate = ui.create("a")

    for response in (bad_name, no_value, bad_date, bad_tags):
        assert response.status_code == 400
        assert 'class="error"' in response.text
    assert duplicate.status_code == 400
    assert VALUE not in bad_name.text + duplicate.text


def test_delete_recover_and_purge(ui: Ui) -> None:
    ui.create("doomed")

    ui.post("/ui/secrets/doomed/delete")
    listed = ui.get("/ui/deleted")
    conflict = ui.create("doomed")
    ui.post("/ui/deleted/doomed/recover")
    recovered = ui.get("/ui")
    ui.post("/ui/secrets/doomed/delete")
    wrong = ui.post("/ui/deleted/doomed/purge", {"confirm": "nope"})
    purged = ui.post("/ui/deleted/doomed/purge", {"confirm": "doomed"})

    assert "doomed" in listed.text
    assert conflict.status_code == 400
    assert "doomed" in recovered.text
    assert wrong.status_code == 400
    assert purged.status_code == 303
    assert "doomed" not in ui.get("/ui/deleted").text


def test_missing_secret_is_404(ui: Ui) -> None:
    assert ui.get("/ui/secrets/missing").status_code == 404


def test_logout(ui: Ui) -> None:
    ui.post("/ui/logout")

    assert ui.get("/ui").status_code == 303


def test_idle_timeout(vault: Vault, ui: Ui) -> None:
    vault.clock.advance(7 * 3600)
    assert ui.get("/ui").status_code == 200
    vault.clock.advance(8 * 3600 + 1)

    assert ui.get("/ui").status_code == 303


def test_static_assets(vault: Vault) -> None:
    for name in ("htmx.min.js", "app.js", "vault.css"):
        assert vault.client.get(f"/ui/static/{name}").status_code == 200


def test_output_is_escaped(ui: Ui) -> None:
    ui.create("a", content_type="<script>alert(1)</script>")

    assert "<script>alert" not in ui.get("/ui").text


def test_copy_of_disabled_value_is_refused(ui: Ui) -> None:
    ui.create("a")
    version = ui.version("a")
    ui.post(f"/ui/secrets/a/versions/{version}")

    refused = ui.post(f"/ui/secrets/a/versions/{version}/value")

    assert refused.status_code == 403
    assert refused.json() == {"error": "Disabled; enable it to see the value."}
    assert VALUE not in refused.text
