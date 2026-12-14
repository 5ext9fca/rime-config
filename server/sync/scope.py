"""Per-user dictionary scope extension."""

from server.errors import APIError
from server.identity.authentication import require
from server.shared import component, load_scope
from server.storage.database import transaction


def extend_scope(db, user, names, base, limit):
    if not isinstance(names, list) or not names:
        raise ValueError("Invalid dictionary list")
    for name in names:
        component(name)
        if ".userdb" in name.casefold():
            raise ValueError("Invalid dictionary name")
    old = [
        r[0]
        for r in db.execute("SELECT name FROM dictionary_scopes WHERE user=?", (user,))
    ]
    check(set(base) | set(old), limit)
    merged = set(base) | set(old) | set(names)
    if len(merged) > limit or len({n.casefold() for n in merged}) != len(merged):
        raise ValueError("Dictionary limit or case collision")
    db.executemany(
        "INSERT OR IGNORE INTO dictionary_scopes VALUES (?,?)",
        [(user, n) for n in names],
    )
    return sorted(merged)


def check(names, limit):

    if len(names) > limit or len({n.casefold() for n in names}) != len(names):
        raise APIError(503, "Invalid effective scope")


def effective(db, user, settings, scope_path):
    try:
        scope = load_scope(scope_path)
    except (ValueError,TypeError,KeyError,RecursionError) as exc:
        raise APIError(503,"Invalid server scope") from exc
    section = scope["dictionaries"]
    if section["enabled"]:
        names = set(section["names"])
        if settings["auto_expand_dictionaries"]:
            names.update(
                row[0]
                for row in db.execute(
                    "SELECT name FROM dictionary_scopes WHERE user=?", (user,)
                )
            )
            section["names"] = sorted(names)
        check(names, settings["max_dictionaries"])
    return scope


def expand(settings, path, scope_path, token, payload):
    users = settings["users"]
    with transaction(path, write=True) as db:
        identity, _ = require(db, users, token)
        scope = effective(db, identity["user"], settings, scope_path)
        if (
            not settings["auto_expand_dictionaries"]
            or not scope["dictionaries"]["enabled"]
        ):
            raise APIError(403, "Scope expansion disabled")
        if set(payload) != {"names"}:
            raise APIError(400, "Invalid scope payload")
        return {
            "names": extend_scope(
                db,
                identity["user"],
                payload["names"],
                scope["dictionaries"]["names"],
                settings["max_dictionaries"],
            )
        }
