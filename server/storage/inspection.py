import base64
import json

from server.shared import PHRASE, component, validate_snapshot
from server.storage import schema
from server.storage import repository


def unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Duplicate key")
    return result


def read(db, user, version):
    if version:
        return repository.read(db, user)
    revision, payload = db.execute(
        "SELECT revision,payload FROM states WHERE user=?", (user,)
    ).fetchone()
    if not isinstance(payload, str):
        raise TypeError("Invalid payload")
    return revision, json.loads(payload, object_pairs_hook=unique)


def users(db, version):
    table = "user_states" if version else "states"
    for (user,) in db.execute(f"SELECT user FROM {table} ORDER BY user"):
        yield component(user)


def validate(revision, state):
    if (
        type(revision) != int
        or revision < 0
        or not isinstance(state, dict)
        or set(state) != {"configuration", "dictionaries"}
        or not all(isinstance(x, dict) for x in state.values())
    ):
        raise ValueError("Invalid state")
    for name, value in state["configuration"].items():
        if not isinstance(name, str):
            raise TypeError("Invalid configuration key")
        name.encode()
        if value is not None:
            if not isinstance(value, str):
                raise ValueError("Invalid configuration")
            base64.b64decode(value, validate=True).decode("utf-8-sig")
    for owner, entries in state["dictionaries"].items():
        component(owner)
        if not isinstance(entries, dict):
            raise TypeError("Invalid owner")
        for name, value in entries.items():
            if not isinstance(value, str):
                raise TypeError("Invalid snapshot")
            validate_snapshot(base64.b64decode(value, validate=True), owner, name)


def inspect(db):
    version = schema.version(db)
    if (
        db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]
        or db.execute("PRAGMA foreign_key_check").fetchone()
    ):
        raise ValueError("Integrity failure")
    if (
        version
        and db.execute(
            "SELECT 1 FROM legacy_configuration WHERE name=?", (PHRASE,)
        ).fetchone()
    ):
        raise ValueError("Ambiguous phrase")
    for user, device in db.execute("SELECT user,device FROM credentials"):
        component(user)
        component(device)
    for user, name in db.execute("SELECT user,name FROM dictionary_scopes"):
        component(user)
        component(name)
        if ".userdb" in name.casefold():
            raise ValueError("Invalid dictionary grant")
    for (user,) in db.execute("SELECT user FROM enrollment"):
        component(user)
    for user in users(db, version):
        validate(*read(db, user, version))
    counts = {
        table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in schema.expected(version)
    }
    return {"version": version, "counts": counts, "integrity": "ok"}


def metadata_digest(db):
    """Compare identity, grants and scheduling records without exposing them."""
    import hashlib

    digest = hashlib.sha256()
    for table in sorted(schema.expected(0).keys() - {"states"}):
        digest.update(table.encode())
        for row in db.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            digest.update(json.dumps(row, allow_nan=False).encode())
    return digest.digest()
