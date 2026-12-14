"""Refresh explicitly selected GitHub dictionary blobs at a pinned commit."""

import hashlib
import json
import math
from pathlib import Path
import re
import urllib.parse
import urllib.request

from client.storage.config_paths import relative_name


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
        from client.providers.resources import allowed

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


def get_bytes(url, timeout, limit):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "rime-config-client",
            "Accept": "application/vnd.github+json",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if urllib.parse.urlparse(response.url).scheme != "https":
            raise ValueError("拒绝非 HTTPS 下载")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("上游响应超过下载大小限制")
    return data


def github_index(config):
    source = config["source"]
    base = "https://api.github.com/repos/" + source["repository"]
    ref = urllib.parse.quote(source["ref"], safe="")
    timeout = config["timeout_seconds"]
    commit = json.loads(get_bytes(base + "/commits/" + ref, timeout, 2 * 1024 * 1024))
    sha = commit["sha"]
    if not isinstance(sha, str) or not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("GitHub 提交 SHA 无效")
    tree_sha = commit["commit"]["tree"]["sha"]
    if not isinstance(tree_sha, str) or not re.fullmatch("[0-9a-f]{40}", tree_sha):
        raise ValueError("GitHub tree SHA 无效")
    tree = json.loads(
        get_bytes(
            base + "/git/trees/" + tree_sha + "?recursive=1", timeout, 16 * 1024 * 1024
        )
    )
    if tree.get("truncated"):
        raise ValueError("上游文件清单被截断，拒绝刷新")
    entries = {item["path"]: item for item in tree["tree"]}
    selected = {}
    for name in source["files"]:
        item = entries.get(name)
        if (
            not item
            or item.get("type") != "blob"
            or item.get("mode") not in ("100644", "100755")
        ):
            raise ValueError(f"上游词典缺失或不是普通文件: {name}")
        if not re.fullmatch("[0-9a-f]{40}", item.get("sha", "")):
            raise ValueError(f"上游文件哈希无效: {name}")
        if type(item.get("size")) is not int or item["size"] <= 0:
            raise ValueError(f"上游词典大小无效: {name}")
        selected[name] = item
    if sum(item["size"] for item in selected.values()) > config["max_download_bytes"]:
        raise ValueError("词典总大小超过 max_download_bytes")
    return sha, selected


def validate_blob(name, data, item):
    blob_sha = hashlib.sha1(
        b"blob " + str(len(data)).encode() + b"\0" + data
    ).hexdigest()
    if len(data) != item["size"] or blob_sha != item["sha"]:
        raise ValueError(f"词典完整性校验失败: {name}")
    if name == "lua/lunar.db":
        return
    if name.endswith(".json"):
        json.loads(data)
    text = data.decode("utf-8-sig")
    if not text.strip() or "\0" in text:
        raise ValueError(f"词典文本无效: {name}")
    if name.endswith(".dict.yaml"):
        if (
            not re.search(r"^---\s*$", text, re.M)
            or not re.search(r"^\.\.\.\s*$", text, re.M)
            or not re.search(r"^name:\s*\S+", text, re.M)
        ):
            raise ValueError(f"缺少 Rime 词典头: {name}")


def fingerprint(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
