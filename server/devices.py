"""Local-only device administration."""

import json
import secrets
import sqlite3
from contextlib import closing
from server import credentials
from client.core.dictionary_format import component


def execute(a, parser):
    s = json.loads(a.settings.read_text())
    path = a.settings.parent / s["database"]
    if not path.is_file():
        parser.error("Initialize database first")
    if a.user not in s["users"]:
        parser.error("Unknown user")
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if a.action == "rotate":
            token = secrets.token_urlsafe(48)
            h = credentials.digest(token)
            db.execute("INSERT INTO reserved_tokens VALUES (?)", (h,))
            db.execute("INSERT OR REPLACE INTO enrollment VALUES (?,?)", (a.user, h))
        elif a.action == "list":
            for row in db.execute(
                "SELECT device,current!='' FROM credentials WHERE user=?", (a.user,)
            ):
                print(row[0], "active" if row[1] else "revoked")
        else:
            key = (a.user, component(a.device or ""))
            sql = (
                "UPDATE credentials SET seed='',current='',previous='',previous_until=0 WHERE user=? AND device=?"
                if a.action == "revoke"
                else "DELETE FROM credentials WHERE user=? AND device=? AND current=''"
            )
            if not db.execute(sql, key).rowcount:
                parser.error("Unknown device or not revoked")
    if a.action == "rotate":
        print(token)


if __name__ == "__main__":
    raise SystemExit("请使用 python -m server --help")
