"""Offline migration and local-only device administration."""

import argparse
import json
import os
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from server import database, credentials, backups
from client.core.dictionary_format import component
from client.config.identity import valid_token


def migrate(db, devices):
    if db.execute("SELECT 1 FROM maintenance WHERE key='devices-v2'").fetchone():
        return
    rows = {(r[0], r[1]): r for r in db.execute("SELECT * FROM credentials")}
    db.execute("DELETE FROM credentials")
    seen = set()
    for d in devices:
        user, device = component(d["user"]), component(d["device"])
        if (user, device.lower()) in seen:
            raise ValueError("Duplicate installation")
        seen.add((user, device.lower()))
        seed = credentials.digest(valid_token(d["token"]))
        old = rows.get((user, device))
        row = old if old and old[2] == seed else (user, device, seed, seed, "", 0)
        for h in set(row[2:5]) - {""}:
            db.execute("INSERT INTO reserved_tokens VALUES (?)", (h,))
        db.execute("INSERT INTO credentials VALUES(?,?,?,?,?,?)", row)
    for row in rows.values():
        for h in set(row[2:5]) - {""}:
            db.execute("INSERT OR IGNORE INTO reserved_tokens VALUES (?)", (h,))
        db.execute("INSERT OR IGNORE INTO credentials VALUES (?,?,'','','',0)", row[:2])
    db.execute("INSERT INTO maintenance VALUES('devices-v2',1)")


def execute(a,parser):
    s = json.loads(a.settings.read_text())
    path = a.settings.parent / s["database"]
    if not path.is_file():
        parser.error("Initialize database first")
    if a.action == "migrate":
        if not s.get("devices"):
            parser.error("Expected legacy settings")
        policy = dict(
            s.get(
                "backups",
                dict(interval_seconds=86400, retention_days=30, keep_minimum=7),
            ),
            enabled=True,
        )
        if (
            backups.backups(path, policy, settings_path=a.settings, force=True)[
                "status"
            ]
            != "success"
        ):
            raise ValueError("Backup failed")
    elif a.user not in s["users"]:
        parser.error("Unknown user")
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        database.initialize(db)
        if a.action == "migrate":
            migrate(db, s["devices"])
            print(json.dumps({"users": sorted({d["user"] for d in s["devices"]})}))
        elif a.action == "rotate":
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
