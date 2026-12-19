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


@pytest.mark.parametrize(
    "footer",
    ["BREAKING CHANGE: the old setting is gone", "BREAKING-CHANGE: the port moved"],
)
def test_breaking_change_footer_is_accepted(tmp_path: Path, footer: str) -> None:
    assert _check(tmp_path, f"feat: x\n\n{footer}").returncode == 0


@pytest.mark.parametrize(
    "footer",
    [
        "Breaking change: the old setting is gone",
        "BREAKING CHANGES: the old setting is gone",
        "BREAKING CHANGE the old setting is gone",
        "BREAKING CHANGE:",
    ],
)
def test_misspelled_breaking_footer_is_rejected(tmp_path: Path, footer: str) -> None:
    result = _check(tmp_path, f"feat: x\n\n{footer}")

    assert result.returncode == 1
    assert "BREAKING CHANGE: <what breaks>" in result.stderr


def test_diff_below_the_scissors_line_is_ignored(tmp_path: Path) -> None:
    message = "feat: x\n# ------------------------ >8 ------------------------\nBreaking change: a"

    assert _check(tmp_path, message).returncode == 0


def test_range_checks_the_footers_of_every_commit(tmp_path: Path) -> None:
    git = [
        "git",
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "-c",
        "commit.gpgsign=false",
        "-c",
        f"core.hooksPath={tmp_path}",
    ]
    for command in (
        ["init", "-q"],
        ["commit", "-q", "--allow-empty", "-m", "chore: start"],
        ["commit", "-q", "--allow-empty", "-m", "feat: x", "-m", "Breaking change: y"],
    ):
        subprocess.run([*git, *command], cwd=tmp_path, check=True)  # noqa: S603

    result = subprocess.run(  # noqa: S603  # fixed command of the test
        [sys.executable, str(SCRIPT), "--range", "HEAD~1..HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "Breaking change: y" in result.stderr
