import json

from server.errors import APIError
from server.shared import protocol, validate_snapshot


def apply(state, revision, device, patch, configs, names, settings):
    if not isinstance(patch, dict) or set(patch) != protocol.PATCH_FIELDS:
        raise APIError(400, "Invalid patch fields")
    if type(patch["base_revision"]) is not int or patch["base_revision"] < 0:
        raise APIError(400, "Invalid base_revision")
    if patch["base_revision"] != revision:
        raise APIError(409, "Revision changed; pull and merge again")
    if not isinstance(patch["configuration"], dict) or not isinstance(
        patch["dictionaries"], dict
    ):
        raise APIError(400, "Expected patch maps")
    for name, value in patch["configuration"].items():
        if name not in configs:
            raise APIError(403, "Configuration is outside server scope")
        if value is not None:
            protocol.decode(value)
    for name, value in patch["dictionaries"].items():
        if name not in names:
            raise APIError(403, "Dictionary is outside server scope")
        validate_snapshot(protocol.decode(value), device["device"], name)

    config = {
        k: v
        for k, v in patch["configuration"].items()
        if k not in state["configuration"] or state["configuration"][k] != v
    }
    owner = device["device"]
    values = {
        k: v
        for k, v in patch["dictionaries"].items()
        if state["dictionaries"].get(owner, {}).get(k) != v
    }
    state["configuration"].update(config)
    if values:
        state["dictionaries"].setdefault(owner, {}).update(values)
    if len(json.dumps(state, sort_keys=True)) > settings["max_state_bytes"]:
        raise APIError(413, "User state quota exceeded")
    return config, values
