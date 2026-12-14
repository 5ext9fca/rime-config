import time, json
from pathlib import Path
from server.storage.database import transaction
from server.settings import load


def settings(path):
    value, database, _ = load(path)
    return database, value["backups"]


def healthy(path, poll_seconds):
    database, policy = settings(path)
    value = json.loads((database.parent / "backup-worker.json").read_text())
    now = time.time()
    if not 0 <= now - value["checked_at"] <= max(180, poll_seconds * 3):
        return False
    if not policy["enabled"]:
        return value["status"] == "disabled"
    last = value.get("last_success_at", 0)
    return (
        value["status"] in ("success", "not-due", "busy")
        and last > 0
        and 0 <= now - last <= policy["interval_seconds"] + 600 + poll_seconds
    )


FORMAT = 2


def acquire(database, policy, now, force):
    with transaction(database, write=True) as db:
        row = db.execute(
            "SELECT timestamp FROM maintenance WHERE key='backup'"
        ).fetchone()
        saved_format = db.execute(
            "SELECT timestamp FROM maintenance WHERE key='backup-format'"
        ).fetchone()
        if (
            not force
            and row
            and saved_format
            and saved_format[0] >= FORMAT
            and now - row[0] < policy["interval_seconds"]
        ):
            return {"status": "not-due", "last_success_at": row[0]}
        running = db.execute(
            "SELECT timestamp FROM maintenance WHERE key='backup-running'"
        ).fetchone()
        if running and now - running[0] < 600:
            return {"status": "busy"}
        db.execute(
            "INSERT OR REPLACE INTO maintenance VALUES ('backup-running',?)", (now,)
        )


def finish(database, now, success):
    with transaction(database, write=True) as db:
        if success:
            db.executemany(
                "INSERT OR REPLACE INTO maintenance VALUES (?,?)",
                [("backup", now), ("backup-format", FORMAT)],
            )
        db.execute(
            "DELETE FROM maintenance WHERE key='backup-running' AND timestamp=?", (now,)
        )
