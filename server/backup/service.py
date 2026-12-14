import json
import time
from pathlib import Path

from server.backup.retention import prune
from server.backup.scheduler import acquire, finish, settings
from server.backup.snapshot import publish
from server.settings import validate_backup_policy
from server.shared import atomic_write
from server.storage.database import transaction


def backups(database, policy, *, settings_path, now=None, force=False):
    from server.shared import lock_exclusive, safe_path

    validate_backup_policy(policy)
    if not policy["enabled"]:
        return {"status": "disabled"}
    path = safe_path(Path(database).parent, "backup.lock")
    with path.open("a") as lock:
        try:
            lock_exclusive(lock)
        except OSError:
            return {"status": "busy"}
        return _backups_locked(
            database, policy, now=now, settings_path=settings_path, force=force
        )


def _backups_locked(database, policy, *, settings_path, now=None, force=False):
    """Publish a verified complete backup set, then prune only complete sets."""
    validate_backup_policy(policy)
    if not policy["enabled"]:
        return {"status": "disabled"}

    now = time.time() if now is None else now
    root = Path(database).parent / "backups"

    pending = acquire(database, policy, now, force)
    if pending:
        return pending
    try:
        manifest = publish(database, root, settings_path, now)
    except BaseException:
        finish(database, now, False)
        raise
    finish(database, now, True)
    result = {"status": "success", "manifest": manifest.name, "last_success_at": now}
    try:
        result["removed_sets"] = prune(root, manifest, policy, now)
    except Exception as exc:  # noqa: BLE001 - pruning cannot invalidate a verified set
        result["cleanup_error"] = type(exc).__name__
    return result


def tick(path, force=False):
    database, policy = settings(path)
    heartbeat = database.parent / "backup-worker.json"
    if not database.is_file():
        raise ValueError("Application database is not initialized")
    try:
        result = backups(database, policy, settings_path=path, force=force)
        with transaction(database) as db:
            row = db.execute(
                "SELECT timestamp FROM maintenance WHERE key='backup'"
            ).fetchone()
        result.update(checked_at=time.time(), last_success_at=row[0] if row else 0)
        atomic_write(heartbeat, json.dumps(result).encode())
        return result
    except Exception as exc:
        # Never log settings content, tokens, vocabulary or exception payloads.
        atomic_write(
            heartbeat,
            json.dumps(
                {
                    "status": "failed",
                    "checked_at": time.time(),
                    "error_type": type(exc).__name__,
                }
            ).encode(),
        )
        raise
