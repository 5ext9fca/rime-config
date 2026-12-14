"""Refresh explicitly selected GitHub dictionary blobs at a pinned commit."""

import hashlib
import json
import math
import re
from pathlib import Path

from client.storage.config_paths import MODEL, relative_name, safe_path


class RefreshError(RuntimeError):
    """A failed refresh, with the old success receipt preserved."""


def load_config(path, personal_files):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    keys = {
        "enabled",
        "interval_seconds",
        "retry_seconds",
        "timeout_seconds",
        "max_download_bytes",
        "source",
    }
    if (
        not isinstance(config, dict)
        or type(config.get("version")) is not int
        or config["version"] != 2
    ):
        raise ValueError("第三方资源要求 version=2")
    else:
        keys.update({"version", "model"})
        from client.storage.config_paths import MODEL

        m = config.get("model")
        if (
            not isinstance(m, dict)
            or set(m) != {"enabled", "repository", "tag", "asset", "max_download_bytes"}
            or type(m["enabled"]) != bool
            or m["asset"] != MODEL
            or m["repository"] != "amzxyz/rime-wanxiang-data"
            or m["tag"] != "LTS"
            or type(m["max_download_bytes"]) != int
            or m["max_download_bytes"] <= 0
        ):
            raise ValueError("模型配置无效")
    if not isinstance(config, dict) or set(config) != keys:
        raise ValueError("第三方配置字段必须为: " + ", ".join(sorted(keys)))
    if type(config["enabled"]) is not bool:
        raise ValueError("enabled 必须为布尔值")
    for key in (
        "interval_seconds",
        "retry_seconds",
        "timeout_seconds",
        "max_download_bytes",
    ):
        value = config[key]
        if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key} 必须为有限正数")
    if type(config["max_download_bytes"]) is not int:
        raise ValueError("max_download_bytes 必须为整数")
    source = config["source"]
    if not isinstance(source, dict) or set(source) != {"repository", "ref", "files"}:
        raise ValueError("source 必须包含 repository、ref、files")
    if not isinstance(source["repository"], str) or not re.fullmatch(
        r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source["repository"]
    ):
        raise ValueError("repository 必须为 GitHub owner/repo")
    if not isinstance(source["ref"], str) or not source["ref"].strip():
        raise ValueError("ref 必须是分支、标签或提交 SHA")
    files = source["files"]
    if (
        not isinstance(files, list)
        or not files
        or not all(isinstance(n, str) for n in files)
    ):
        raise ValueError("source.files 必须是非空文件列表")
    if len({name.casefold() for name in files}) != len(files):
        raise ValueError("source.files 不能重复")
    for name in files:
        relative_name(name)
        p = relative_name(name.casefold())

        if not allowed(name):
            raise ValueError(f"禁止托管资源: {name}")
        for personal in personal_files:
            q = relative_name(personal.casefold())
            if p == q or p in q.parents or q in p.parents:
                raise ValueError(f"第三方词典与个人配置清单冲突: {name}")
    from client.config.paths import platform_key

    frontend = {"windows": "weasel.yaml", "macos": "squirrel.yaml"}.get(platform_key())
    source["files"] = [
        n for n in files if n not in ("squirrel.yaml", "weasel.yaml") or n == frontend
    ]
    return config


def fingerprint(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()


def allowed(name):
    relative_name(name.casefold())
    return bool(
        re.fullmatch(
            r"(?:default|squirrel|weasel|symbols_caps_v|symbols_v)\.yaml|(?:rime_ice|melt_eng|radical_pinyin|t9|double_pinyin(?:_[a-z]+)?)\.schema\.yaml|(?:rime_ice|melt_eng|radical_pinyin)\.dict\.yaml|(?:cn|en)_dicts/[a-z0-9_]+(?:\.dict\.yaml|\.txt)|opencc/[a-z0-9_]+\.(?:json|txt)|lua/lunar\.db|lua/(?:cold_word_drop/)?(?!hx_)[a-z0-9_]+\.lua",
            name,
        )
    )


def seed(name):
    return name.startswith("lua/cold_word_drop/") and name.endswith("_words.lua")


def names(cfg):
    files = list(cfg["source"]["files"])
    if cfg.get("model", {}).get("enabled"):
        files.append(MODEL)
    return [n for n in files if not seed(n)]


def resource(root, name):
    if name != MODEL and not allowed(name):
        raise ValueError("非法资源路径")
    return safe_path(root, name, resource=True)
