"""Persistent device rotation, per-user scope additions and managed backups."""

import hashlib
import hmac
import time


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def authenticate(db, users, token, refresh=False, now=None):
    now = time.time() if now is None else now
    hashed = digest(token)
    for user, device, current, previous, until in db.execute(
        "SELECT user,device,current,previous,previous_until FROM credentials WHERE current!=''"
    ):
        if user not in users:
            continue
        identity = {"user": user, "device": device}
        if hmac.compare_digest(hashed, current):
            return identity, "current"
        if (
            previous
            and hmac.compare_digest(hashed, previous)
            and (refresh or now < until)
        ):
            return identity, "previous"
    return None, None


def register(db, user, payload):
    from client.config.identity import valid_token
    from client.core.dictionary_format import component

    if set(payload) != {"device", "token"}:
        raise ValueError()
    device = component(payload["device"])
    if len(device) > 128:
        raise ValueError()
    h = digest(valid_token(payload["token"]))
    row = db.execute(
        "SELECT device,current FROM credentials WHERE user=? AND device=? COLLATE NOCASE",
        (user, device),
    ).fetchone()
    if row:
        if row != (device, h):
            raise PermissionError()
    else:
        if (
            db.execute(
                "SELECT count(*) FROM credentials WHERE user=?", (user,)
            ).fetchone()[0]
            >= 128
        ):
            raise PermissionError()
        if not db.execute(
            "INSERT OR IGNORE INTO reserved_tokens VALUES (?)", (h,)
        ).rowcount:
            raise PermissionError()
        db.execute("INSERT INTO credentials VALUES(?,?,?,?,'',0)", (user, device, h, h))
    return {"status": "registered", "user": user, "device": device}


def rotate(db, device, auth_kind, token, now=None):
    from client.config.identity import valid_token

    valid_token(token)
    now = time.time() if now is None else now
    key = (device["user"], device["device"])
    current, previous, until = db.execute(
        "SELECT current,previous,previous_until FROM credentials WHERE user=? AND device=?",
        key,
    ).fetchone()
    new = digest(token)
    if hmac.compare_digest(new, current):
        return {"status": "rotated"}  # lost response retry, including expired grace
    if auth_kind != "current" or (previous and now < until):
        raise PermissionError("Rotation already pending or in grace period")
    if not db.execute(
        "INSERT OR IGNORE INTO reserved_tokens VALUES (?)", (new,)
    ).rowcount:
        raise ValueError("Cannot reuse previous token")
    db.execute(
        "UPDATE credentials SET current=?,previous=?,previous_until=? WHERE user=? AND device=?",
        (new, current, now + 86400, *key),
    )
    return {"status": "rotated"}
