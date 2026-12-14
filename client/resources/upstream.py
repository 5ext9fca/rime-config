"""Refresh explicitly selected GitHub dictionary blobs at a pinned commit."""

import hashlib
import json
import re
import urllib.parse
import urllib.request


from client.resources.policy import MODEL, resource
from client.storage.digests import sha
from client.storage.filesystem import atomic_stream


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


def model(cfg, cache, target):
    m = cfg["model"]
    base = "https://api.github.com/repos/" + m["repository"] + "/releases/"
    release = json.loads(
        get_bytes(base + "tags/" + m["tag"], cfg["timeout_seconds"], 2097152)
    )
    (asset,) = [a for a in release["assets"] if a["name"] == MODEL]
    size = asset["size"]
    digest = asset["digest"]
    if (
        not isinstance(digest, str)
        or not re.fullmatch("sha256:[0-9a-f]{64}", digest)
        or type(size) != int
        or not 0 < size <= m["max_download_bytes"]
        or type(asset["id"]) != int
    ):
        raise ValueError("模型元数据无效")
    expected = digest[7:]
    dest = resource(cache, MODEL)
    if sha(resource(target, MODEL)) != expected and sha(dest) != expected:
        req = urllib.request.Request(
            base + "assets/" + str(asset["id"]),
            headers={"Accept": "application/octet-stream"},
        )
        with urllib.request.urlopen(req, timeout=cfg["timeout_seconds"]) as response:
            if not response.url.startswith("https://"):
                raise ValueError("模型下载要求 HTTPS")
            atomic_stream(dest, response, size, expected)
    return asset["id"], expected
