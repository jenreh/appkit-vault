"""The real `azure-keyvault-secrets` client against the app, in process."""

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import pytest
import requests
from azure.core.credentials import AccessToken
from azure.core.exceptions import (
    ClientAuthenticationError,
    HttpResponseError,
    ResourceExistsError,
    ResourceNotFoundError,
)
from azure.core.pipeline.transport import HttpTransport
from azure.core.rest._requests_basic import RestRequestsTransportResponse
from azure.keyvault.secrets import SecretClient
from fastapi.testclient import TestClient
from requests.structures import CaseInsensitiveDict
from vault_testkit import BASE_URL, Vault

pytestmark = pytest.mark.usefixtures("each_store")


class AppTransport(HttpTransport):
    """azure-core transport that hands requests to a TestClient."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def send(self, request: Any, **kwargs: Any) -> Any:
        answer = self.client.request(
            request.method,
            request.url,
            headers=dict(request.headers),
            content=request.content,
        )
        response = requests.Response()
        response.status_code = answer.status_code
        response.headers = CaseInsensitiveDict(answer.headers)
        response._content = answer.content
        response._content_consumed = True
        response.reason = answer.reason_phrase
        response.url = request.url
        return RestRequestsTransportResponse(
            request=request, internal_response=response
        )

    def open(self) -> None:
        pass

    def close(self) -> None:
        pass

    def __exit__(self, *args: object) -> None:
        pass


class StaticCredential:
    def __init__(self, token: str) -> None:
        self.token = token
        self.scopes: list[str] = []

    def get_token(self, *scopes: str, **kwargs: Any) -> AccessToken:
        self.scopes.extend(scopes)
        return AccessToken(self.token, int(time.time()) + 3600)


def make_client(vault: Vault, token: str, **kwargs: Any) -> SecretClient:
    return SecretClient(
        vault_url=BASE_URL,
        credential=StaticCredential(token),
        verify_challenge_resource=False,
        transport=AppTransport(vault.client),
        retry_total=0,
        **kwargs,
    )


@pytest.fixture
def secrets_client(vault: Vault) -> Iterator[SecretClient]:
    client = make_client(vault, vault.login()["access_token"])
    with client:
        yield client


def test_set_and_get(secrets_client: SecretClient) -> None:
    created = secrets_client.set_secret(
        "db-password",
        "s3cret",
        content_type="text/plain",
        tags={"env": "dev"},
    )

    latest = secrets_client.get_secret("db-password")
    pinned = secrets_client.get_secret("db-password", created.properties.version)

    assert latest.value == pinned.value == "s3cret"
    assert latest.properties.content_type == "text/plain"
    assert latest.properties.tags == {"env": "dev"}
    assert latest.properties.version == created.properties.version
    assert len(latest.properties.version or "") == 32
    assert latest.id == f"{BASE_URL}/secrets/db-password/{latest.properties.version}"
    assert latest.properties.created_on is not None


def test_names_are_case_insensitive(secrets_client: SecretClient) -> None:
    secrets_client.set_secret("Mixed-Case", "1")

    assert secrets_client.get_secret("mixed-case").value == "1"


@pytest.mark.parametrize("version", ["7.4", "7.5"])
def test_older_api_versions(vault: Vault, version: str) -> None:
    client = make_client(vault, vault.login()["access_token"], api_version=version)

    client.set_secret("a", "b")

    assert client.get_secret("a").value == "b"


def test_list_pages_without_values(secrets_client: SecretClient) -> None:
    for index in range(5):
        secrets_client.set_secret(f"secret-{index}", "value")

    pages = [
        list(page)
        for page in secrets_client.list_properties_of_secrets(max_page_size=2).by_page()
    ]

    assert [len(page) for page in pages] == [2, 2, 1]
    assert [item.name for page in pages for item in page] == [
        f"secret-{index}" for index in range(5)
    ]
    assert pages[0][0].id == f"{BASE_URL}/secrets/secret-0"


def test_versions_and_property_updates(secrets_client: SecretClient) -> None:
    first = secrets_client.set_secret("a", "1")
    second = secrets_client.set_secret("a", "2")

    versions = list(secrets_client.list_properties_of_secret_versions("a"))
    expires = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
    updated = secrets_client.update_secret_properties(
        "a",
        first.properties.version,
        content_type="json",
        expires_on=expires,
        tags={"x": "y"},
    )

    assert {item.version for item in versions} == {
        first.properties.version,
        second.properties.version,
    }
    assert updated.content_type == "json"
    assert updated.expires_on == expires
    assert updated.tags == {"x": "y"}
    assert secrets_client.get_secret("a").value == "2"


def test_update_latest_version(secrets_client: SecretClient) -> None:
    secrets_client.set_secret("a", "1")

    updated = secrets_client.update_secret_properties("a", content_type="x")

    assert updated.content_type == "x"


def test_disabled_secret_is_forbidden(secrets_client: SecretClient) -> None:
    secrets_client.set_secret("a", "1", enabled=False)

    with pytest.raises(HttpResponseError) as error:
        secrets_client.get_secret("a")

    assert error.value.status_code == 403
    assert error_code(error.value) == "Forbidden"


def error_code(error: HttpResponseError) -> str | None:
    return error.error.code if error.error else None


def test_not_found(secrets_client: SecretClient) -> None:
    with pytest.raises(ResourceNotFoundError) as error:
        secrets_client.get_secret("missing")

    assert error_code(error.value) == "SecretNotFound"


def test_invalid_name_is_rejected(secrets_client: SecretClient) -> None:
    with pytest.raises(HttpResponseError) as error:
        secrets_client.set_secret("bad_name", "1")

    assert error.value.status_code == 400
    assert error_code(error.value) == "BadParameter"


def test_delete_recover_purge(secrets_client: SecretClient) -> None:
    secrets_client.set_secret("a", "1")

    deleted = secrets_client.begin_delete_secret("a").result()

    assert deleted.recovery_id == f"{BASE_URL}/deletedsecrets/a"
    assert deleted.deleted_date is not None
    assert [item.name for item in secrets_client.list_deleted_secrets()] == ["a"]
    assert secrets_client.get_deleted_secret("a").name == "a"
    assert list(secrets_client.list_properties_of_secrets()) == []
    with pytest.raises(ResourceNotFoundError):
        secrets_client.get_secret("a")
    with pytest.raises(ResourceExistsError) as conflict:
        secrets_client.set_secret("a", "2")
    assert error_code(conflict.value) == "Conflict"

    secrets_client.begin_recover_deleted_secret("a").wait()
    assert secrets_client.get_secret("a").value == "1"

    secrets_client.begin_delete_secret("a").wait()
    secrets_client.purge_deleted_secret("a")
    assert list(secrets_client.list_deleted_secrets()) == []
    secrets_client.set_secret("a", "3")
    assert secrets_client.get_secret("a").value == "3"


def test_challenge_then_token(vault: Vault) -> None:
    client = vault.client

    response = client.get("/secrets/a?api-version=7.5")

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == (
        'Bearer authorization="https://localhost:8443/auth", '
        'resource="https://vault.azure.net"'
    )


def test_bad_token_is_an_authentication_error(vault: Vault) -> None:
    client = make_client(vault, "not-a-token")

    with pytest.raises(ClientAuthenticationError):
        client.get_secret("a")


def test_api_version_is_required(vault: Vault) -> None:
    headers = vault.auth_header()

    missing = vault.client.get("/secrets", headers=headers)
    unknown = vault.client.get("/secrets?api-version=2.0", headers=headers)

    assert missing.status_code == unknown.status_code == 400
    assert missing.json()["error"]["code"] == "BadParameter"


@pytest.mark.parametrize(
    "body",
    [
        b"not json",
        b"[]",
        b"{}",
        b'{"value": 1}',
        b'{"value": "x", "attributes": {"exp": "soon"}}',
        b'{"value": "x", "tags": {"a": 1}}',
    ],
)
def test_invalid_bodies(vault: Vault, body: bytes) -> None:
    response = vault.client.put(
        "/secrets/a?api-version=7.5", headers=vault.auth_header(), content=body
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "BadParameter"


def test_oversized_body_is_rejected(vault: Vault) -> None:
    response = vault.client.put(
        "/secrets/a?api-version=7.5",
        headers=vault.auth_header(),
        content=b"x" * 100_000,
    )

    assert response.status_code == 400


def test_next_link_keeps_api_version(vault: Vault) -> None:
    headers = vault.auth_header()
    for name in ("a", "b"):
        vault.client.put(
            f"/secrets/{name}?api-version=7.5", headers=headers, json={"value": "v"}
        )

    page = vault.client.get(
        "/secrets?api-version=7.5&maxresults=1", headers=headers
    ).json()
    follow = urlsplit(page["nextLink"])

    assert follow.netloc == "localhost:8443"
    assert "api-version=7.5" in follow.query
    assert "value" not in page["value"][0]
    bad = vault.client.get("/secrets?api-version=7.5&maxresults=0", headers=headers)
    assert bad.status_code == 400
    skip = vault.client.get("/secrets?api-version=7.5&$skiptoken=zz", headers=headers)
    assert skip.status_code == 400
