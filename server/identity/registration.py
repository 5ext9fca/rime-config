import time
from server.identity.authentication import digest
from server.errors import APIError
from server.storage.database import transaction


def authorize(path, users, token):
    with transaction(path, write=True) as db:
        minute = int(time.time() // 60)
        db.execute("DELETE FROM registration_limit WHERE minute!=?", (minute,))
        db.execute(
            "INSERT INTO registration_limit VALUES (?,1) ON CONFLICT(minute) DO UPDATE SET attempts=attempts+1",
            (minute,),
        )
        attempts = db.execute("SELECT attempts FROM registration_limit").fetchone()[0]
        user = enrolled(db, token)
    if attempts > 60:
        raise APIError(429, "Rate limited")
    if user not in users:
        raise APIError(401, "Invalid registration")
    return user


def enrolled(db, token):
    row = db.execute(
        "SELECT user FROM enrollment WHERE hash=?", (digest(token),)
    ).fetchone()
    return row[0] if row else None


def enroll(path, user, token, payload):
    with transaction(path, write=True) as db:
        if enrolled(db, token) != user:
            raise APIError(401, "Registration expired")
        try:
            return register(db, user, payload)
        except PermissionError:
            raise APIError(409, "Device conflict or limit")


def register(db, user, payload):
    from server.shared import valid_token
    from server.shared import component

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
