"""Complete Rime resources. Downloads are separate from live publication."""

import hashlib
import re

from client.resources import upstream
from client.resources.policy import fingerprint, resource, seed
from client.resources.state import read, write
from client.storage.config_paths import MODEL, safe_path
from client.storage.digests import sha
from client.storage.filesystem import atomic_write


def stage(cfg, target, state):
    cache = safe_path(state / "cache")
    commit, entries = upstream.github_index(cfg)
    hashes = {}
    blobs = read(safe_path(state, "blobs.json"))
    for n, item in entries.items():
        live = resource(target, n)
        if seed(n) and live.exists():
            continue
        path = resource(cache, n)
        digest = blobs.get(item["sha"])
        if not digest or digest != sha(path):
            url = (
                "https://raw.githubusercontent.com/"
                + cfg["source"]["repository"]
                + "/"
                + commit
                + "/"
                + n
            )
            data = upstream.get_bytes(url, cfg["timeout_seconds"], item["size"])
            upstream.validate_blob(n, data, item)
            atomic_write(path, data)
            digest = hashlib.sha256(data).hexdigest()
            blobs[item["sha"]] = digest
        hashes[n] = digest
    write(safe_path(state, "blobs.json"), blobs)
    dependencies(cache, hashes)
    asset = None
    if cfg["model"]["enabled"]:
        asset, hashes[MODEL] = upstream.model(cfg, cache, target)
    before = {n: sha(resource(target, n)) for n in hashes}
    return dict(
        target=str(target),
        config=fingerprint(cfg),
        commit=commit,
        asset=asset,
        before=before,
        files=hashes,
    )


def dependencies(cache, files):
    """Check concrete dependencies in the supported upstream recipe."""
    required = set()
    for n in files:
        if n.endswith(".schema.yaml"):
            data = resource(cache, n).read_text(encoding="utf-8-sig")
            if not re.search(
                r"^\s*schema_id:\s*" + re.escape(n[:-12]) + r"\s*(?:#.*)?$", data, re.M
            ):
                raise ValueError("方案标识错误 " + n)
            for module in re.findall(r"^\s*-\s+lua_\w+@\*([\w.]+)", data, re.M):
                required.add("lua/" + module.replace(".", "/") + ".lua")
            for name in re.findall(
                r"^\s+(?:__include|__patch):\s*(symbols_\w+):", data, re.M
            ):
                required.add(name + ".yaml")
            if n == "rime_ice.schema.yaml":
                required.update(
                    [
                        "melt_eng.schema.yaml",
                        "radical_pinyin.schema.yaml",
                        "default.yaml",
                        "opencc/emoji.json",
                        "lua/lunar.db",
                    ]
                )
                required.update(
                    v + ".dict.yaml" for v in ("rime_ice", "melt_eng", "radical_pinyin")
                )
        elif n in ("rime_ice.dict.yaml", "melt_eng.dict.yaml"):
            header = (
                resource(cache, n).read_text(encoding="utf-8-sig").split("...", 1)[0]
            )
            required.update(
                t + ".dict.yaml"
                for t in re.findall(r"^\s*-\s+((?:cn|en)_dicts/\w+)", header, re.M)
            )
        elif n.startswith("opencc/") and n.endswith(".json"):
            required.update(
                "opencc/" + v
                for v in re.findall(
                    r'"file"\s*:\s*"([^"]+)"', resource(cache, n).read_text()
                )
            )
    if required - set(files):
        raise ValueError("缺少依赖 " + ", ".join(sorted(required - set(files))))
