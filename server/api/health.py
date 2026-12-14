from server.storage.database import transaction
from server.storage.schema import current, expected, SchemaError
from server.shared import INFO
from server.errors import APIError


def health(path):
    with transaction(path) as db:
        try:
            current(db)
        except SchemaError:
            raise APIError(503, "Incompatible schema")
        for table in expected(1):
            db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
    return {"status": "ok", **INFO}
