"""Smoke test so a freshly generated project has a green `task test`.

Replace with real tests as the project grows.
"""

import appkit_vault


def test_version() -> None:
    assert isinstance(appkit_vault.__version__, str)
