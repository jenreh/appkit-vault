"""Rules of the secret service that both the REST API and the UI rely on."""

from pathlib import Path

import pytest
from vault_testkit import FakeClock, make_settings

from appkit_vault.crypto.envelope import DataCipher, generate_data_key
from appkit_vault.storage.database import Database
from appkit_vault.storage.secrets import (
    UNSET,
    AlreadyExistsError,
    DeletedConflictError,
    InvalidSecretError,
    PropertyChanges,
    SecretProperties,
    SecretService,
)

pytestmark = pytest.mark.usefixtures("each_store")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def service(tmp_path: Path, clock: FakeClock) -> SecretService:
    cipher = DataCipher(generate_data_key())
    return SecretService(
        Database(make_settings(tmp_path).database_source), cipher, clock
    )


class TestCreate:
    def test_new_name(self, service: SecretService) -> None:
        assert service.create("api-key", "1").value == "1"

    def test_existing_name_in_any_case(self, service: SecretService) -> None:
        service.create("api-key", "1")

        with pytest.raises(AlreadyExistsError, match="add a new version"):
            service.create("API-Key", "2")

    def test_deleted_name(self, service: SecretService) -> None:
        service.create("api-key", "1")
        service.delete("api-key")

        with pytest.raises(DeletedConflictError):
            service.create("api-key", "2")


class TestSearch:
    def test_filters_and_sorts(self, service: SecretService, clock: FakeClock) -> None:
        for name in ("db-password", "api-key", "db-user"):
            service.set(name, "x")
            clock.advance(10)

        by_name = service.search("db")
        newest_first = service.search("", sort="updated", descending=True)

        assert [r.name for r in by_name] == ["db-password", "db-user"]
        assert [r.name for r in newest_first] == ["db-user", "api-key", "db-password"]


class TestNames:
    @pytest.mark.parametrize(
        "lookup",
        ["get", "properties", "list_versions", "delete", "get_deleted", "recover"],
    )
    def test_every_lookup_validates_the_name(
        self, service: SecretService, lookup: str
    ) -> None:
        with pytest.raises(InvalidSecretError):
            getattr(service, lookup)("bad_name")


class TestUpdate:
    def test_only_named_properties_change(self, service: SecretService) -> None:
        service.set(
            "a", "1", SecretProperties(content_type="text/plain", tags={"k": "v"})
        )

        record = service.update("a", None, PropertyChanges(enabled=False))

        assert record.properties == SecretProperties(
            content_type="text/plain", enabled=False, tags={"k": "v"}
        )

    def test_none_clears_a_property(self, service: SecretService) -> None:
        service.set("a", "1", SecretProperties(content_type="text/plain"))

        record = service.update("a", None, PropertyChanges(content_type=None))

        assert record.properties.content_type is None

    def test_unset_is_the_default(self) -> None:
        assert PropertyChanges().content_type is UNSET
