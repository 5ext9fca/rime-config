"""SQLite schema initialization."""


def initialize(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS credentials (user TEXT, device TEXT, seed TEXT, current TEXT, previous TEXT, previous_until REAL, PRIMARY KEY(user,device))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS dictionary_scopes (user TEXT, name TEXT, PRIMARY KEY(user,name))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS maintenance (key TEXT PRIMARY KEY, timestamp REAL)"
    )

    db.execute(
        "CREATE TABLE IF NOT EXISTS enrollment (user TEXT PRIMARY KEY, hash TEXT UNIQUE)"
    )
    db.execute("CREATE TABLE IF NOT EXISTS reserved_tokens (hash TEXT PRIMARY KEY)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS registration_limit (minute INTEGER PRIMARY KEY, attempts INTEGER)"
    )
