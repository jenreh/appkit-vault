"""Private files: atomic writes and a lock between processes."""

import os
import sys
import tempfile
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path

PRIVATE_DIR = 0o700
PUBLIC_DIR = 0o755
READ_ONLY = 0o400


def ensure_dir(path: Path, mode: int = PRIVATE_DIR) -> Path:
    path.mkdir(mode=mode, parents=True, exist_ok=True)
    with suppress(PermissionError):
        path.chmod(mode)
    return path


def write_atomic(path: Path, data: bytes, mode: int = READ_ONLY) -> None:
    """Replace `path` so that readers see the old or the new content only."""
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    temp = Path(temp_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if sys.platform != "win32":
            # On Windows the profile folder's ACL keeps files private, and a
            # read-only file could not be replaced.
            temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    fsync_dir(path.parent)


def fsync_dir(path: Path) -> None:
    if os.name != "posix":
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


if sys.platform == "win32":
    import msvcrt

    def _lock(descriptor: int) -> None:
        # Locks the first byte; LK_LOCK gives up with OSError after ten seconds.
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_LOCK, 1)

    def _unlock(descriptor: int) -> None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_EX)

    def _unlock(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


@contextmanager
def file_lock(path: Path) -> Generator[None]:
    """Exclusive lock between processes while the block runs."""
    with path.open("a") as handle:
        _lock(handle.fileno())
        try:
            yield
        finally:
            _unlock(handle.fileno())
