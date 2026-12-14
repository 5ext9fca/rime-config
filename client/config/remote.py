import json
import math
import urllib.parse
from pathlib import Path

from client.core.protocol import STATE


def state_url(url):
    url = url.rstrip("/")
    return url if url.endswith(STATE) else url + STATE


def load_remote(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    return validate_remote(config)


def validate_remote(config):
    required = {
        "enabled",
        "url",
        "interval_seconds",
        "retry_seconds",
        "timeout_seconds",
    }
    if not isinstance(config, dict) or set(config) != required | {
        "token_refresh_seconds",
        "auto_expand_dictionaries",
    }:
        raise ValueError(
            "remote.json 字段不符，请按模板补齐 token_refresh_seconds 和 auto_expand_dictionaries"
        )
    if (
        type(config.get("token_refresh_seconds", 0)) is not int
        or config.get("token_refresh_seconds", 0) < 0
        or 0 < config.get("token_refresh_seconds", 0) < 86400
    ):
        raise ValueError("token_refresh_seconds must be 0 or at least 86400")
    if type(config.get("auto_expand_dictionaries", False)) is not bool:
        raise ValueError("auto_expand_dictionaries must be boolean")
    if type(config["enabled"]) is not bool:
        raise ValueError("remote.enabled must be boolean")
    parsed = urllib.parse.urlsplit(config["url"])
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or parsed.path != STATE
    ):
        raise ValueError(
            "remote.url must be https://HOST/rime/v1/state without credentials or query"
        )
    for key in ("interval_seconds", "retry_seconds", "timeout_seconds"):
        value = config[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"Invalid remote.{key}")
    return config
