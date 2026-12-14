from server.shared import PHRASE


def read(db, user):
    row = db.execute(
        "SELECT revision FROM user_states WHERE user=?", (user,)
    ).fetchone()
    config = dict(
        db.execute(
            "SELECT name,content FROM legacy_configuration WHERE user=?", (user,)
        )
    )
    phrase = db.execute("SELECT content FROM phrases WHERE user=?", (user,)).fetchone()
    if phrase:
        config[PHRASE] = phrase[0]
    owners = {
        d: {}
        for (d,) in db.execute(
            "SELECT device FROM dictionary_owners WHERE user=?", (user,)
        )
    }
    for device, name, content in db.execute(
        "SELECT device,name,content FROM dictionary_snapshots WHERE user=?", (user,)
    ):
        owners[device][name] = content
    return row[0] if row else 0, {"configuration": config, "dictionaries": owners}


def write(db, user, revision, config, owners):
    db.execute(
        "INSERT INTO user_states VALUES (?,?) ON CONFLICT(user) DO UPDATE SET revision=excluded.revision",
        (user, revision),
    )
    if PHRASE in config:
        db.execute(
            "INSERT INTO phrases VALUES (?,?) ON CONFLICT(user) DO UPDATE SET content=excluded.content",
            (user, config[PHRASE]),
        )
    for owner, values in owners.items():
        db.execute(
            "INSERT OR IGNORE INTO dictionary_owners VALUES (?,?)", (user, owner)
        )
        db.executemany(
            "INSERT INTO dictionary_snapshots VALUES (?,?,?,?) ON CONFLICT(user,device,name) DO UPDATE SET content=excluded.content",
            ((user, owner, name, value) for name, value in values.items()),
        )
