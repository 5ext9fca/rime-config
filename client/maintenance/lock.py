"""Shared frontend maintenance exclusion, independent of any frontend."""

import contextlib
import hashlib
import threading

from pathlib import Path
from client.storage.config_paths import safe_path
from client.storage.file_lock import lock_exclusive


_local = threading.local()


@contextlib.contextmanager
def maintenance_lock(target):
    root = Path.home() / ".local/state/rime-config/frontend-locks"
    safe_path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = hashlib.sha256(str(Path(target).resolve()).encode()).hexdigest()
    if getattr(_local, "key", None) == key:
        yield
        return
    with safe_path(root, key + ".lock").open("a") as stream:
        lock_exclusive(stream)
        _local.key = key
        try:
            yield
        finally:
            _local.key = None
