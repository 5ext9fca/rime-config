"""Coordinate offline migration, backup and post-commit verification."""

import shutil
import time

from server.backup.snapshot import publish
from server.shared import lock_exclusive, safe_path
from server.storage import inspection
from server.storage.conversion import convert
from server.storage.database import transaction


def run(path, settings_path, target=None, dry_run=False, *, converter=convert):
    if not path.is_file():
        raise ValueError("Missing database")
    with safe_path(path.parent, "backup.lock").open("a") as lock:
        lock_exclusive(lock)
        change = target is not None and not dry_run
        with transaction(path, write=change) as db:
            before = inspection.inspect(db)
            source = before["version"]
            if target is None or source == target:
                return before
            size = (
                db.execute("PRAGMA page_count").fetchone()[0]
                * db.execute("PRAGMA page_size").fetchone()[0]
            )
            if shutil.disk_usage(path.parent).free < 4 * size:
                raise OSError("Insufficient space")
            if dry_run:
                return dict(before, target=target)
            # The reserved write lock prevents changes between archive and conversion.
            manifest = publish(
                path, path.parent / "migration-archives", settings_path, time.time()
            )
            metadata = inspection.metadata_digest(db)
            converter(db, source, target)
            after = inspection.inspect(db)
            if metadata != inspection.metadata_digest(db):
                raise ValueError("Metadata changed")
            for table, count in before["counts"].items():
                if table in after["counts"] and after["counts"][table] != count:
                    raise ValueError("Record count changed")
            if (
                before["counts"]["user_states" if source else "states"]
                != after["counts"]["user_states" if target else "states"]
            ):
                raise ValueError("User count changed")
        with transaction(path) as db:
            if inspection.inspect(db) != after:
                raise ValueError("Post-commit check failed")
        return dict(after, archive=str(manifest))
