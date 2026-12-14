import json
import os
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from server.backup.manifest import backup_entry, file_hash
from server.shared import atomic_write, load_scope


def publish(database, root, settings_path, now):
    if root.is_symlink():
        raise ValueError("Backup directory is a symlink")
    root.mkdir(mode=0o700, exist_ok=True)
    temp = root / ("auto-" + str(time.time_ns()) + ".tmp")
    try:
        settings_path = Path(settings_path)
        settings_data = settings_path.read_bytes()
        settings = json.loads(settings_data)
        scope_path = (settings_path.parent / settings["scope"]).resolve()
        scope_data = scope_path.read_bytes()
        load_scope(scope_path)
        if (settings_path.parent / settings["database"]).resolve() != Path(
            database
        ).resolve():
            raise ValueError("Database changed")
        # Restrict permissions before SQLite writes any private content.
        fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        deadline = time.monotonic() + 300

        def progress(status, remaining, total):
            if time.monotonic() > deadline:
                raise TimeoutError("Backup exceeded time budget")

        with (
            closing(
                sqlite3.connect(
                    Path(database).resolve().as_uri() + "?mode=ro", uri=True
                )
            ) as source,
            closing(sqlite3.connect(temp)) as dest,
        ):
            source.backup(dest, pages=256, progress=progress)
            dest.execute("DELETE FROM maintenance WHERE key='backup-running'")
            dest.commit()
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup integrity failure")
        if (
            settings_path.read_bytes() != settings_data
            or scope_path.read_bytes() != scope_data
        ):
            raise ValueError("Server configuration changed during backup")
        with temp.open("r+b") as stream:
            os.fsync(stream.fileno())
        final = temp.with_suffix(".sqlite3")
        os.replace(temp, final)
        paths = [final]
        for suffix, data in (
            (".settings.json", settings_data),
            (".scope.json", scope_data),
        ):
            p = temp.with_suffix(suffix)
            atomic_write(p, data)
            paths.append(p)
        manifest = temp.with_suffix(".manifest.json")
        atomic_write(
            manifest,
            json.dumps(
                {
                    "version": 1,
                    "status": "complete",
                    "created_at": now,
                    "files": {p.name: file_hash(p) for p in paths},
                },
                indent=2,
            ).encode(),
        )
        if backup_entry(manifest) is None:
            raise ValueError("Published backup verification failed")
        return manifest
    finally:
        temp.unlink(missing_ok=True)
