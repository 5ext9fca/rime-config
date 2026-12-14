"""Complete Rime resources. Downloads are separate from live publication."""

import hashlib
import json
import re
import urllib.request
from client.storage.config_paths import safe_path, relative_name, MODEL
from client.storage.filesystem import atomic_write, atomic_stream
from client.providers import third_party as upstream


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


_cache = {}


def sha(path, fresh=False):
    if not path.exists():
        return None
    stat = path.stat()
    key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if not fresh and _cache.get(path, (None,))[0] == key:
        return _cache[path][1]
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            h.update(chunk)
    _cache[path] = (key, h.hexdigest())
    return h.hexdigest()


def model(cfg, cache, target):
    m = cfg["model"]
    base = "https://api.github.com/repos/" + m["repository"] + "/releases/"
    release = json.loads(
        upstream.get_bytes(base + "tags/" + m["tag"], cfg["timeout_seconds"], 2097152)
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


def read(path):
    return json.loads(path.read_text(encoding="utf8")) if path.exists() else {}


def write(path, value):
    atomic_write(path, json.dumps(value, sort_keys=True).encode())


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
        asset, hashes[MODEL] = model(cfg, cache, target)
    before = {n: sha(resource(target, n)) for n in hashes}
    return dict(
        target=str(target),
        config=upstream.fingerprint(cfg),
        commit=commit,
        asset=asset,
        before=before,
        files=hashes,
    )


def copy_verified(src, dest, expected):
    with src.open("rb") as stream:
        atomic_stream(dest, stream, src.stat().st_size, expected)


def publish(target, state, plan, deploy):
    import uuid

    changed = {n: v for n, v in plan["files"].items() if v != plan["before"][n]}
    live = safe_path(state, "transaction.json")
    session = uuid.uuid4().hex
    backup = safe_path(state / "backups" / session)
    for n in changed:
        if plan["before"][n]:
            copy_verified(
                resource(target, n), resource(backup / "files", n), plan["before"][n]
            )
    journal = dict(
        session=session,
        target=str(target),
        status="prepared",
        files={n: dict(before=plan["before"][n], after=v) for n, v in changed.items()},
    )
    write(backup / "journal.json", journal)
    write(live, journal)
    try:
        for n, v in changed.items():
            dest = resource(target, n)
            if sha(dest, True) != plan["before"][n]:
                raise ValueError("资源已被修改")
            copy_verified(resource(state / "cache", n), dest, v)
        result = deploy()
        if result == "deferred":
            recover(target, state, None)
            return "deferred"
        if result != "success" or any(
            sha(resource(target, n), True) != v
            for n, v in plan["files"].items()
            if not seed(n)
        ):
            raise ValueError("部署结果或指纹无效")
        write(safe_path(state, "receipt.json"), dict(plan, session=session))
    except Exception:
        recover(target, state, deploy)
        raise
    finish(state, journal)
    return "updated"


def finish(state, journal):
    path = state / "backups" / journal["session"]
    safe_path(path)
    write(safe_path(path, "journal.json"), dict(journal, status="applied"))
    safe_path(state, "transaction.json").unlink()


def recover(target, state, deploy):
    live = safe_path(state, "transaction.json")
    j = read(live)
    if not j:
        return
    if j["target"] != str(target) or not re.fullmatch("[0-9a-f]{32}", j["session"]):
        raise ValueError("恢复目标不匹配")
    if read(safe_path(state, "receipt.json")).get("session") == j["session"]:
        finish(state, j)
        return
    for n, item in j["files"].items():
        dest = resource(target, n)
        current = sha(dest, True)
        if current == item["before"]:
            continue
        if current != item["after"]:
            raise ValueError("回滚遇到本地修改，请检查备份：" + n)
        if item["before"]:
            copy_verified(
                resource(state / "backups" / j["session"] / "files", n),
                dest,
                item["before"],
            )
        else:
            dest.unlink()
    if deploy and deploy() != "success":
        raise ValueError("回滚部署未完成")
    live.unlink()


def update(
    cfg, target, state, executor, policy, deploy, force=False, check=False, adopt=False
):
    import time
    from client.maintenance.lock import maintenance_lock
    from client.storage.file_lock import lock_exclusive
    from client.providers.third_party import fingerprint, RefreshError

    if state == target or state in target.parents or target in state.parents:
        raise ValueError("状态路径重叠")
    safe_path(state)
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    schedule = safe_path(state, "schedule.json")
    consent = safe_path(state, "approved.json")
    review = safe_path(state, "review.json")
    receipt = safe_path(state, "receipt.json")
    pending = safe_path(state, "candidate.json")
    key = fingerprint(cfg)
    now = time.time()
    with safe_path(state, "lock").open("a") as lock:
        lock_exclusive(lock)
        last = read(schedule)
        if last and last["target"] != str(target):
            raise ValueError("升级目标不匹配")

        def later(seconds, blocked=True):
            write(
                schedule,
                dict(
                    config=key,
                    target=str(target),
                    next_attempt=now + seconds,
                    blocked=blocked,
                ),
            )

        def idle():
            return (
                policy["enabled"]
                and executor.observe_idle(policy["idle_seconds"]).permits_maintenance
            )

        try:
            if safe_path(state, "transaction.json").exists():
                if check:
                    raise ValueError("请先恢复未完成事务")
                if not idle():
                    return "deferred"
                with maintenance_lock(target):
                    recover(target, state, deploy)
            if not cfg["enabled"]:
                return "disabled"
            if (
                not (force or check or adopt)
                and last.get("config") == key
                and now < last["next_attempt"]
            ):
                return "waiting" if last.get("blocked") else "not-due"
            plan = read(pending)
            if (
                force
                or check
                or adopt
                or plan.get("config") != key
                or plan.get("target") != str(target)
                or now >= plan.get("expires", 0)
            ):
                plan = stage(cfg, target, state)
            expires = plan.pop("expires", now + cfg["interval_seconds"])
            if check:
                pending.unlink(missing_ok=True)
                consent.unlink(missing_ok=True)
            if adopt:
                if read(review) != plan:
                    raise ValueError("检查后资源已变化，请重新检查")
                write(consent, plan)
            approved = read(consent) == plan
            old = read(receipt)
            trusted = old.get("files", {}) if old.get("target") == str(target) else {}
            changes = [n for n, v in plan["files"].items() if plan["before"][n] != v]
            conflicts = [
                n
                for n in changes
                if plan["before"][n] is not None and trusted.get(n) != plan["before"][n]
            ]
            if check or conflicts:
                for n in changes:
                    print("待接管" if n in conflicts else "更新", n)
                if check:
                    write(review, plan)
                    return "checked"
                if not approved:
                    later(cfg["retry_seconds"])
                    raise RefreshError(
                        "请先运行 rime-sync resources check，再运行 rime-sync resources adopt"
                    )

            if not changes:
                if any(sha(resource(target, n)) != v for n, v in plan["files"].items()):
                    raise ValueError("资源与候选版本不一致")
                write(receipt, plan)
                result = "unchanged"
            else:
                if not idle():
                    write(pending, dict(plan, expires=expires))
                    later(30)
                    return "deferred"
                with maintenance_lock(target):
                    if not idle():
                        return "deferred"
                    if any(
                        sha(resource(target, n), True) != v
                        for n, v in plan["before"].items()
                    ):
                        raise ValueError("暂存后资源已变化")
                    result = publish(target, state, plan, deploy)
            pending.unlink(missing_ok=True)
            if result != "deferred":
                review.unlink(missing_ok=True)
                consent.unlink(missing_ok=True)
            later(
                30 if result == "deferred" else cfg["interval_seconds"],
                result == "deferred",
            )
            return result
        except RefreshError:
            raise
        except Exception as exc:
            later(cfg["retry_seconds"])
            pending.unlink(missing_ok=True)
            raise RefreshError("资源升级失败，保留备份并重试：" + str(exc)) from exc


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
