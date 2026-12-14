from contextlib import closing
import sqlite3
from server import database
from server.settings import load
from server.api.application import application


def create_app(settings_path=None):
    settings, db_path, scope_path = load(settings_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        existing = {
            r[0]
            for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if (
            existing
            and not {
                "states",
                "credentials",
                "enrollment",
                "reserved_tokens",
                "registration_limit",
                "dictionary_scopes",
                "maintenance",
            }
            <= existing
        ):
            raise ValueError("Unsupported database schema")
        database.initialize(db)
        db.execute(
            "CREATE TABLE IF NOT EXISTS states (user TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)"
        )

    return application(settings, db_path, scope_path)
