from server.shared import INFO, compatible, load_scope
from server.api.protocol import body
from server.api.health import health
from server.identity import registration, rotation
from server.identity.authentication import require
from server.storage.database import transaction
from server import scopes
from server.errors import APIError


def dispatch(environ, settings, path, scope_path, transact):
    route = environ.get("PATH_INFO", "")
    method = environ.get("REQUEST_METHOD", "")
    if route == "/healthz" and method == "GET":
        return 200, health(path)
    if route.startswith("/rime/") and not compatible(
        environ.get("HTTP_X_RIME_SYNC_VERSION")
    ):
        return 400, {"error": "unsupported_version", **INFO}
    if route == "/rime/v1/version":
        return (200, INFO) if method == "GET" else (405, {"error": "Use GET"})
    auth = environ.get("HTTP_AUTHORIZATION", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    users = settings["users"]
    if route == "/rime/v1/devices/register":
        if method != "POST":
            raise APIError(405, "Use POST")
        user = registration.authorize(path, users, token)
        return 200, registration.enroll(path, user, token, body(environ, settings))
    state = route == "/rime/v1/state"
    refresh = route == "/rime/v1/token/refresh"
    if not state and not refresh and route != "/rime/v1/scope/dictionaries":
        raise APIError(404, "Not found")
    if state and method == "GET":
        return 200, transact(None, token)
    with transaction(path) as db:
        identity, _ = require(db, users, token, refresh)
    if method != ("PATCH" if state else "POST"):
        raise APIError(405, "Use GET or PATCH")
    payload = body(environ, settings)
    if state:
        return 200, transact(identity, token, payload)
    if refresh:
        return 200, rotation.refresh(path, users, token, payload)
    with transaction(path, write=True) as db:
        identity, _ = require(db, users, token)
        scope = load_scope(scope_path)
        if (
            not settings["auto_expand_dictionaries"]
            or not scope["dictionaries"]["enabled"]
        ):
            raise APIError(403, "Scope expansion disabled")
        if set(payload) != {"names"}:
            raise APIError(400, "Invalid scope payload")
        return 200, {
            "names": scopes.extend_scope(
                db,
                identity["user"],
                payload["names"],
                scope["dictionaries"]["names"],
                settings["max_dictionaries"],
            )
        }
