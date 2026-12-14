import json
import os
from pathlib import Path

from server.shared import component, load_scope


def load(settings_path=None):
    path = Path(
        settings_path or os.environ.get("RIME_SETTINGS", "/config/settings.json")
    )
    settings = json.loads(path.read_text())
    required = {"database", "scope", "max_request_bytes", "max_state_bytes", "users"}
    if set(settings) != required | {
        "auto_expand_dictionaries",
        "max_dictionaries",
        "backups",
    }:
        raise ValueError("Invalid server settings fields")
    for key in ("max_request_bytes", "max_state_bytes"):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError("Invalid size limit")
    auto_expand = settings["auto_expand_dictionaries"]
    max_dictionaries = settings["max_dictionaries"]
    backup_policy = settings["backups"]
    if (
        type(auto_expand) is not bool
        or type(max_dictionaries) is not int
        or not 1 <= max_dictionaries <= 1024
    ):
        raise ValueError("Invalid scope expansion policy")
    validate_backup_policy(backup_policy)
    scope_path = (path.parent / settings["scope"]).resolve()
    load_scope(scope_path)
    users = settings["users"]
    if (
        not isinstance(users, list)
        or not users
        or len(set(map(component, users))) != len(users)
    ):
        raise ValueError("Invalid users")
    db_path = (path.parent / settings["database"]).resolve()
    return settings, db_path, scope_path


def validate_backup_policy(policy):
    fields = {"enabled", "interval_seconds", "retention_days", "keep_minimum"}
    if (
        not isinstance(policy, dict)
        or set(policy) != fields
        or type(policy["enabled"]) is not bool
        or any(
            type(policy[k]) is not int or policy[k] < 1 for k in fields - {"enabled"}
        )
    ):
        raise ValueError("Invalid backup policy")
    return policy
