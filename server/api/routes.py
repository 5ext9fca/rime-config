from server.api.health import health
from server.api.protocol import body
from server.errors import APIError
from server.identity import registration, rotation
from server.identity.authentication import require
from server.shared import INFO, compatible
from server.storage.database import transaction
from server.sync.scope import expand
from server.sync.service import transact


def dispatch(environ, settings, path, scope_path):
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
        return 200, transact(settings, path, scope_path, token)
    with transaction(path) as db:
        require(db, users, token, refresh)
    if method != ("PATCH" if state else "POST"):
        raise APIError(405, "Use GET or PATCH")
    payload = body(environ, settings)
    if state:
        return 200, transact(settings, path, scope_path, token, payload)
    if refresh:
        return 200, rotation.refresh(path, users, token, payload)
    return 200, expand(settings, path, scope_path, token, payload)
