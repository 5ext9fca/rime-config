import json
import shutil
import time

from server.backup.snapshot import publish
from server.shared import PHRASE, lock_exclusive, safe_path
from server.storage import inspection, schema
from server.storage.database import transaction
from server.sync import repository


def convert(db, source, target):
    schema.create(db, target)
    for user in inspection.users(db, source):
        revision, state = inspection.read(db, user, source)
        if target:
            config = state["configuration"]
            repository.write(db, user, revision, config, state["dictionaries"])
            db.executemany(
                "INSERT INTO legacy_configuration VALUES (?,?,?)",
                ((user, k, v) for k, v in config.items() if k != PHRASE),
            )
        else:
            db.execute(
                "INSERT INTO states VALUES (?,?,?)",
                (user, revision, json.dumps(state, sort_keys=True)),
            )
        if inspection.read(db, user, target) != (revision, state):
            raise ValueError("Round trip failed")
    for table in reversed(schema.SPLIT if source else schema.LEGACY):
        db.execute(f"DROP TABLE {table}")
    db.execute(f"PRAGMA user_version={target}")


def run(path, settings_path, target=None, dry_run=False):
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
            convert(db, source, target)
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
