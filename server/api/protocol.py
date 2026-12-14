import json

from server.errors import APIError
from server.shared import HEADER, __version__


def reply(start_response, status, value):
    data = json.dumps(value, ensure_ascii=False).encode()
    statuses = {
        200: "OK",
        400: "Bad Request",
        401: "Unauthorized",
        403: "Forbidden",
        404: "Not Found",
        405: "Method Not Allowed",
        409: "Conflict",
        411: "Length Required",
        413: "Content Too Large",
        415: "Unsupported Media Type",
        429: "Too Many Requests",
        503: "Service Unavailable",
    }
    start_response(
        f"{status} {statuses[status]}",
        [
            (HEADER, __version__),
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(data))),
            ("Cache-Control", "private, no-store"),
            ("X-Content-Type-Options", "nosniff"),
        ],
    )
    return [data]


def body(environ, settings):
    if environ.get("CONTENT_TYPE", "").split(";")[0] != "application/json":
        raise APIError(415, "Expected application/json")
    size = environ.get("CONTENT_LENGTH", "")
    if not size:
        raise APIError(411, "Content-Length required")
    if not size.isdigit():
        raise APIError(400, "Invalid Content-Length")
    size = int(size)
    if size > settings["max_request_bytes"]:
        raise APIError(413, "Request too large")
    body = environ["wsgi.input"].read(size)
    if len(body) != size:
        raise APIError(400, "Incomplete body")
    payload = json.loads(body)
    if not isinstance(payload, dict):
        raise APIError(400, "Expected JSON object")
    return payload
