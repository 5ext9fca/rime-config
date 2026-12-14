"""The release version is also consumed by Hatch and the server image."""

import re

__version__ = "1.2.0"
HEADER = "X-Rime-Sync-Version"
MAJOR = int(__version__.split(".")[0])
MINIMUM = (MAJOR, 2 if MAJOR == 1 else 0, 0)
INFO = {"version": __version__, "minimum": ".".join(map(str, MINIMUM))}


def compatible(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value
    ):
        return False
    parts = tuple(map(int, value.split(".")))
    return parts[0] == MAJOR and parts >= MINIMUM
