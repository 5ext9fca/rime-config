import json

from server.shared import PHRASE
from server.storage import inspection, repository, schema


def convert(db, source, target):
    schema.create(db, target)
    for user in inspection.users(db, source):
        revision, state = inspection.read(db, user, source)
        if target:
            config = state["configuration"]
            repository.write(db, user, revision, config, state["dictionaries"])
            db.executemany(
                "INSERT INTO legacy_configuration VALUES (?,?,?)",
                ((user, k, v) for k, v in config.items() if k != PHRASE),
            )
        else:
            db.execute(
                "INSERT INTO states VALUES (?,?,?)",
                (user, revision, json.dumps(state, sort_keys=True)),
            )
        if inspection.read(db, user, target) != (revision, state):
            raise ValueError("Round trip failed")
    for table in reversed(schema.SPLIT if source else schema.LEGACY):
        db.execute(f"DROP TABLE {table}")
    db.execute(f"PRAGMA user_version={target}")
