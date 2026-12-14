"""Initialize and load a private, project-local device identity."""

import json
import os
import re
from pathlib import Path

from client.core.dictionary_format import component
from client.storage.config_paths import safe_path


def valid_token(token):
    if (
        not isinstance(token, str)
        or len(token) < 32
        or not token.isascii()
        or not all(33 <= ord(c) <= 126 for c in token)
        or token.startswith("REPLACE_")
    ):
        raise ValueError("令牌至少需要 32 个可打印 ASCII 字符，不能使用占位符")
    return token


def load_identity(path):
    path = Path(os.path.abspath(Path(path).expanduser()))
    safe_path(path.parent, path.name)
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {
        "version",
        "installation_id",
        "token",
        "target",
    }:
        raise ValueError(
            "设备配置字段须为 version、installation_id、token、target；可使用 rime-sync init 初始化"
        )
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("设备配置要求 version=1")
    if not isinstance(value["installation_id"], str):
        raise ValueError("installation_id 必须是字符串")
    component(value["installation_id"])
    valid_token(value["token"])
    if not isinstance(value["target"], str) or not Path(value["target"]).is_absolute():
        raise ValueError("设备配置 target 必须为绝对路径")
    return value


def installation_id(target):
    path = Path(target) / "installation.yaml"
    if not path.exists():
        return None
    # Rime writes a simple top-level scalar. Avoid parsing unrelated YAML fields.
    matches = [
        line
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.startswith("installation_id:")
    ]
    if len(matches) != 1:
        raise ValueError("installation.yaml 的 installation_id 缺失或重复")
    match = re.fullmatch(
        r"""installation_id:[ \t]*(?:"([^"\\]*)"|'([^']*)'|([A-Za-z0-9_.-]+))[ \t]*(?:#.*)?""",
        matches[0],
    )
    if not match:
        raise ValueError("无法读取 installation_id；请使用 Rime 生成的普通字符串格式")
    value = next(v for v in match.groups() if v is not None)
    component(value)
    return value


def target_hint(path):
    """Discovery needs only a path, never a valid device token."""
    safe_path(path.parent, path.name)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return None
    value = data.get("target") if isinstance(data, dict) else None
    return value if isinstance(value, str) and Path(value).is_absolute() else None
