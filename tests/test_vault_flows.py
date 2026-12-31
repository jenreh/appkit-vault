"""Device logins in progress: locking, capacity and polling."""

import threading
from pathlib import Path

import pytest
from vault_testkit import FakeClock, make_settings

from appkit_vault.auth.flows import LoginService
from appkit_vault.auth.identity import AccessPolicy, Allowlist, Identity
from appkit_vault.auth.providers import DeviceStart, LoginError, PendingError
from appkit_vault.storage.database import Database

pytestmark = pytest.mark.usefixtures("each_store")

OCTOCAT = Identity("github", "583231", "octocat")


class SlowGitHub:
    """Hangs on the device code `slow` until released."""

    def __init__(self) -> None:
        self.codes = iter(["slow", "fast", "third", "fourth"])
        self.entered = threading.Event()
        self.release = threading.Event()
        self.started = 0

    def start_device(self) -> DeviceStart:
        self.started += 1
        return DeviceStart(next(self.codes), "CODE", "https://github.com/x", 900, 5)

    def poll_device(self, device_code: str) -> Identity:
        if device_code == "slow":
            self.entered.set()
            self.release.wait(5)
        return OCTOCAT


def service(tmp_path: Path, github: SlowGitHub, max_flows: int = 100) -> LoginService:
    access = AccessPolicy(
        Allowlist.parse(""), Database(make_settings(tmp_path).database_source)
    )
    return LoginService(github, access, FakeClock(), max_flows=max_flows)


def test_a_slow_github_answer_does_not_block_other_logins(tmp_path: Path) -> None:
    github = SlowGitHub()
    logins = service(tmp_path, github)
    slow, fast = logins.start_device("cli"), logins.start_device("cli")
    waiting = threading.Thread(target=logins.poll, args=(slow.id, "cli"))
    waiting.start()
    assert github.entered.wait(5)

    finished: list[Identity] = []
    other = threading.Thread(
        target=lambda: finished.append(logins.poll(fast.id, "cli"))
    )
    other.start()
    other.join(timeout=2)
    done_while_github_hangs = list(finished)
    github.release.set()
    waiting.join(timeout=5)

    assert done_while_github_hangs == [OCTOCAT]


def test_a_second_poll_during_a_github_call_waits(tmp_path: Path) -> None:
    github = SlowGitHub()
    logins = service(tmp_path, github)
    slow = logins.start_device("cli")
    waiting = threading.Thread(target=logins.poll, args=(slow.id, "cli"))
    waiting.start()
    assert github.entered.wait(5)

    with pytest.raises(PendingError):
        logins.poll(slow.id, "cli")
    github.release.set()
    waiting.join(timeout=5)


def test_full_table_refuses_new_logins_and_keeps_old_ones(tmp_path: Path) -> None:
    github = SlowGitHub()
    logins = service(tmp_path, github, max_flows=2)
    first = logins.start_device("cli")
    logins.start_device("cli")

    with pytest.raises(LoginError, match="Too many"):
        logins.start_device("cli")

    assert github.started == 2
    github.release.set()
    assert logins.poll(first.id, "cli") == OCTOCAT
