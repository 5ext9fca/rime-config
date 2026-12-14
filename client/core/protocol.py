"""Pure v1 wire contract. No credentials, I/O or transport exceptions."""

import base64

from client.core.dictionary_format import component
from client.core.manifest import phrase_files, validate_scope

PREFIX = "/rime/v1/"
VERSION = PREFIX + "version"
STATE = PREFIX + "state"
REGISTER = PREFIX + "devices/register"
REFRESH = PREFIX + "token/refresh"
EXPAND = PREFIX + "scope/dictionaries"
PATCH_FIELDS = {"base_revision", "configuration", "dictionaries"}


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(value):
    if not isinstance(value, str):
        raise TypeError("Expected base64 string")
    data = base64.b64decode(value, validate=True)
    data.decode("utf-8-sig")
    return data


def state_response(identity, revision, scope, state, configs, names):
    return {
        "revision": revision,
        "user": identity["user"],
        "device": identity["device"],
        "scope": scope,
        "configuration": {
            k: v for k, v in state["configuration"].items() if k in configs
        },
        "dictionaries": {
            owner: {k: v for k, v in values.items() if k in names}
            for owner, values in state["dictionaries"].items()
        },
    }


def validate_state(value):
    """Validate the envelope. Decode selected files only at point of use."""
    if not isinstance(value, dict):
        raise TypeError("Expected state object")
    component(value["user"])
    component(value["device"])
    if type(value["revision"]) is not int or value["revision"] < 0:
        raise ValueError()
    scope = validate_scope(value["scope"])
    config = value["configuration"]
    owners = value["dictionaries"]
    if (
        not isinstance(config, dict)
        or not isinstance(owners, dict)
        or set(config).difference(phrase_files(scope))
        or any(v is not None and not isinstance(v, str) for v in config.values())
    ):
        raise ValueError()
    section = scope["dictionaries"]
    names = set(section["names"]) if section["enabled"] else set()
    for owner, files in owners.items():
        component(owner)
        if (
            not isinstance(files, dict)
            or set(files) - names
            or not all(isinstance(v, str) for v in files.values())
        ):
            raise ValueError()
    return value
