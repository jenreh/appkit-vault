"""cliff.toml: the suggested version and the release notes."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

CONFIG = Path(__file__).parents[1] / "cliff.toml"
ENV = os.environ | {
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.com",
}


def _run(repo: Path, *command: str) -> str:
    return subprocess.run(  # noqa: S603  # fixed commands of the test
        command, cwd=repo, env=ENV, capture_output=True, text=True, check=True
    ).stdout


def _repo(path: Path, *messages: str) -> Path:
    """A repository released as v0.2.0, followed by `messages`."""
    _run(path, "git", "init", "-q")
    for index, message in enumerate(("chore: release v0.2.0", *messages)):
        _run(path, "git", "commit", "-q", "--allow-empty", "-m", message)
        if index == 0:
            _run(path, "git", "tag", "v0.2.0")
    return path


def _cliff(repo: Path, *args: str) -> str:
    executable = shutil.which("git-cliff")
    assert executable, "git-cliff is a dev dependency"
    return _run(repo, executable, "--config", str(CONFIG), *args)


@pytest.mark.parametrize(
    ("messages", "version"),
    [
        (("fix: a",), "v0.2.1"),
        (("fix: a", "feat: b"), "v0.3.0"),
        # Before 1.0.0 a breaking change raises the minor version only.
        (("feat!: c",), "v0.3.0"),
    ],
)
def test_suggested_version(
    tmp_path: Path, messages: tuple[str, ...], version: str
) -> None:
    repo = _repo(tmp_path, *messages)

    assert _cliff(repo, "--bumped-version").strip() == version


def test_notes_list_the_changes_since_the_last_release(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path,
        "feat(ui): add search",
        "fix: keep the session",
        "chore!: require Python 3.14",
        "chore: release v0.3.0",
    )

    notes = _cliff(repo, "--unreleased", "--tag", "v0.3.0", "--strip", "all")

    assert "### Features\n\n- **ui:** add search" in notes
    assert "### Bug fixes\n\n- keep the session" in notes
    assert "**Breaking:** require Python 3.14" in notes
    assert "release v0" not in notes
