import json


def read(db, user):
    row = db.execute(
        "SELECT revision,payload FROM states WHERE user=?", (user,)
    ).fetchone()
    return (
        (row[0], json.loads(row[1]))
        if row
        else (0, {"configuration": {}, "dictionaries": {}})
    )


def write(db, user, revision, state, owner, config, values):
    db.execute(
        "INSERT OR REPLACE INTO states VALUES (?,?,?)",
        (user, revision, json.dumps(state, sort_keys=True)),
    )
