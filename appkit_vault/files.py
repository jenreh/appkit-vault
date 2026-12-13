"""Private files: atomic writes and a lock between processes."""

import os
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


@contextmanager
def file_lock(path: Path) -> Generator[None]:
    """Exclusive lock while the block runs; a no-op where fcntl is missing."""
    try:
        import fcntl  # noqa: PLC0415
    except ImportError:
        yield
        return
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)
