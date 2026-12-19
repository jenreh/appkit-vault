"""The commit message rule of the hook and of CI."""

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "check_commit_msg.py"


def _check(tmp_path: Path, message: str) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "COMMIT_EDITMSG"
    path.write_text(message, encoding="utf-8")
    return subprocess.run(  # noqa: S603  # fixed commands of the test
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    "message",
    [
        "feat: add a thing",
        "fix(ui): keep the session",
        "feat!: drop the old API",
        "chore: release v0.3.0",
        "Merge pull request #1 from jenreh/feature/x",
        'Revert "feat: add a thing"',
        "# a comment of git\n\ndocs: explain the port\n\nLonger text.",
    ],
)
def test_accepted(tmp_path: Path, message: str) -> None:
    assert _check(tmp_path, message).returncode == 0


@pytest.mark.parametrize(
    "message",
    ["add a thing", "feature: add a thing", "feat:no space", "Fix: x", "feat: ", ""],
)
def test_rejected_with_the_expected_form(tmp_path: Path, message: str) -> None:
    result = _check(tmp_path, message)

    assert result.returncode == 1
    assert "<type>(<scope>)!: <summary>" in result.stderr
