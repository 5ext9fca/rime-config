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


from server.errors import APIError


def require(db, users, token, refresh=False):
    identity, kind = authenticate(db, users, token, refresh)
    if not identity:
        raise APIError(401, "Invalid credentials")
    return identity, kind
