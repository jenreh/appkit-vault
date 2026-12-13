from pathlib import Path
from typing import Any, cast

import pytest
from vault_testkit import Vault

from appkit_vault.config import VaultSettings


@pytest.fixture(autouse=True)
def _no_user_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the developer's vault.env and keychain out of the tests."""
    config = cast("dict[str, Any]", VaultSettings.model_config)
    monkeypatch.setitem(config, "env_file", None)
    # Never touch the developer's login keychain.
    monkeypatch.setenv("VAULT_PASSPHRASE_STORE", "file")


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    return Vault(tmp_path)
