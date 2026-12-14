import json
from pathlib import Path
from client.core.manifest import validate_scope


def load_scope(path):
    return validate_scope(json.loads(Path(path).read_text(encoding="utf-8")))
