import hmac
import time

from server.errors import APIError
from server.identity.authentication import digest, require
from server.storage.database import transaction


def refresh(path, users, token, payload):
    with transaction(path, write=True) as db:
        identity, kind = require(db, users, token, True)
        if set(payload) != {"token"}:
            raise APIError(400, "Invalid rotation payload")
        try:
            return rotate(db, identity, kind, payload["token"])
        except PermissionError:
            raise APIError(409, "Token rotation conflict")


def rotate(db, device, auth_kind, token, now=None):
    from server.shared import valid_token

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
