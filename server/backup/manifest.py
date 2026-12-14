import hashlib
import json
from pathlib import Path


def file_hash(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def backup_entry(manifest):
    import math
    import re

    if manifest.is_symlink() or not re.fullmatch(
        r"auto-[0-9]+\.manifest\.json", manifest.name
    ):
        return None
    try:
        value = json.loads(manifest.read_text())
        prefix = manifest.name.removesuffix(".manifest.json")
        expected = {
            prefix + ".sqlite3",
            prefix + ".settings.json",
            prefix + ".scope.json",
        }
        files = value["files"]
        if (
            value.get("version") != 1
            or value.get("status") != "complete"
            or not isinstance(files, dict)
            or set(files) != expected
        ):
            return None
        stamp = value["created_at"]
        if type(stamp) not in (int, float) or not math.isfinite(stamp) or stamp <= 0:
            return None
        paths = [manifest.parent / name for name in files]
        if any(
            p.is_symlink() or not p.is_file() or file_hash(p) != files[p.name]
            for p in paths
        ):
            return None
        return max(
            stamp, manifest.stat().st_mtime, *(p.stat().st_mtime for p in paths)
        ), paths
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
