import sqlite3
from contextlib import closing, contextmanager


@contextmanager
def transaction(path, *, write=False):
    mode = "rw" if write else "ro"
    with (
        closing(
            sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=20)
        ) as db,
        db,
    ):
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
