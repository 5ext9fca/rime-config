"""SQLite schema initialization."""

import sqlite3
from functools import cache
from contextlib import closing


def initialize(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS credentials (user TEXT, device TEXT, seed TEXT, current TEXT, previous TEXT, previous_until REAL, PRIMARY KEY(user,device))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS dictionary_scopes (user TEXT, name TEXT, PRIMARY KEY(user,name))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS maintenance (key TEXT PRIMARY KEY, timestamp REAL)"
    )

    db.execute(
        "CREATE TABLE IF NOT EXISTS enrollment (user TEXT PRIMARY KEY, hash TEXT UNIQUE)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS reserved_tokens (hash TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS registration_limit (minute INTEGER PRIMARY KEY, attempts INTEGER)"
    )


LEGACY = {
    "states": "user TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL"
}
SPLIT = {
    "user_states": "user TEXT PRIMARY KEY NOT NULL, revision INTEGER NOT NULL CHECK(revision>=0)",
    "phrases": "user TEXT PRIMARY KEY NOT NULL REFERENCES user_states(user), content TEXT",
    "legacy_configuration": "user TEXT NOT NULL REFERENCES user_states(user), name TEXT NOT NULL, content TEXT, PRIMARY KEY(user,name)",
    "dictionary_owners": "user TEXT NOT NULL REFERENCES user_states(user), device TEXT NOT NULL, PRIMARY KEY(user,device)",
    "dictionary_snapshots": "user TEXT NOT NULL, device TEXT NOT NULL, name TEXT NOT NULL, content TEXT NOT NULL, PRIMARY KEY(user,device,name), FOREIGN KEY(user,device) REFERENCES dictionary_owners(user,device)",
}


def create(db, version):
    for table, columns in (SPLIT if version else LEGACY).items():
        db.execute(f"CREATE TABLE {table} ({columns})")


def signature(db):
    return {
        name: "".join(sql.lower().split())
        for name, sql in db.execute(
            "SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'"
        )
    }


@cache
def expected(version):
    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db)
        create(db, version)
        return signature(db)


class SchemaError(ValueError):
    pass


def version(db):
    number = db.execute("PRAGMA user_version").fetchone()[0]
    if number not in (0, 1) or signature(db) != expected(number):
        raise SchemaError("Unsupported database schema")
    return number


def current(db):
    if version(db) != 1:
        raise SchemaError("Offline upgrade required: python -m server database migrate")


def prepare(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists()
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        if fresh:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("BEGIN IMMEDIATE")
            if (
                not signature(db)
                and not db.execute("PRAGMA user_version").fetchone()[0]
            ):
                initialize(db)
                create(db, 1)
                db.execute("PRAGMA user_version=1")
        current(db)
        if not fresh:
            db.execute("PRAGMA journal_mode=WAL")
