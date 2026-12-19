"""Accept Conventional Commit messages only.

The commit-msg hook passes the message file; CI passes `--range <base>..<head>`.
"""

import re
import subprocess
import sys
from pathlib import Path

TYPES = "build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test"
SUBJECT = re.compile(rf"(?:{TYPES})(?:\([\w./-]+\))?!?: \S.*")
# Written by git and GitHub, not by a person.
GENERATED = ("Merge ", 'Revert "')


def subject_of(message: str) -> str:
    lines = (line.strip() for line in message.splitlines())
    return next((line for line in lines if line and not line.startswith("#")), "")


def is_valid(subject: str) -> bool:
    return subject.startswith(GENERATED) or SUBJECT.fullmatch(subject) is not None


def subjects_in(revisions: str) -> list[str]:
    command = ["git", "log", "--no-merges", "--format=%s", revisions]
    log = subprocess.run(command, capture_output=True, text=True, check=True)
    return log.stdout.splitlines()


def main(arguments: list[str]) -> int:
    match arguments:
        case ["--range", revisions]:
            subjects = subjects_in(revisions)
        case [path]:
            subjects = [subject_of(Path(path).read_text(encoding="utf-8"))]
        case _:
            print("Usage: check_commit_msg.py <file> | --range <base>..<head>")
            return 2
    invalid = [subject for subject in subjects if not is_valid(subject)]
    for subject in invalid:
        print(f"Not a Conventional Commit: {subject!r}", file=sys.stderr)
    if invalid:
        print(f"Use <type>(<scope>)!: <summary> with one of: {TYPES}.", file=sys.stderr)
    return 1 if invalid else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
