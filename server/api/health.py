from server.shared import INFO
from server.storage.database import transaction


def health(path):
    with transaction(path) as db:
        db.execute("SELECT 1 FROM states LIMIT 1")
    return {"status": "ok", **INFO}
