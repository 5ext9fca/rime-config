import sqlite3
from server.errors import APIError
from server.api.protocol import reply
from server.api.routes import dispatch


def application(settings, path, scope_path, transact):
    def serve(environ, start_response):
        try:
            status, value = dispatch(environ, settings, path, scope_path, transact)
        except APIError as exc:
            status, value = exc.status, {"error": exc.message}
        except (ValueError, TypeError, KeyError, RecursionError):
            status, value = 400, {"error": "Invalid request or snapshot"}
        except (OSError, sqlite3.Error):
            status, value = 503, {"error": "Storage unavailable"}
        return reply(start_response, status, value)

    return serve
