import json

from client.storage.filesystem import atomic_write


def read(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def write(path, value):
    atomic_write(path, json.dumps(value, sort_keys=True).encode())
