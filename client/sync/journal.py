import json
from pathlib import Path

from client.core.manifest import PHRASE
from client.storage.config_paths import safe_path
from client.storage.filesystem import atomic_write
from client.transport.remote_errors import RemoteError


def check_revision(remote, baseline, pending):
    floor = max(baseline.get("revision", 0), pending.get("base_revision", 0))
    if type(remote["revision"]) is not int or remote["revision"] < floor:
        raise RemoteError("服务端版本回退，请检查数据库恢复记录")


def load(state, binding):
    baseline_path = safe_path(state, "baseline.json")
    baseline = (
        json.loads(baseline_path.read_text(encoding="utf-8"))
        if baseline_path.exists()
        else {}
    )
    pending_path = safe_path(state, "pending.json")
    pending = (
        json.loads(pending_path.read_text(encoding="utf-8"))
        if pending_path.exists()
        else {}
    )
    if set(pending.get("configuration", {})) - {PHRASE}:
        raise RemoteError("待确认提交超出授权范围，已停止同步")
    if pending and set(pending) != {
        "configuration",
        "dictionaries",
        "confirmed_dictionaries",
        "binding",
        "user",
        "base_revision",
    }:
        raise RemoteError("未知的待确认提交格式，请核对备份")
    if set(baseline.get("configuration", {})) - {PHRASE}:
        raise RemoteError("本地基线超出授权范围")

    if pending and pending.get("binding") != binding:
        raise RemoteError("未完成提交属于其他服务或设备，请使用独立状态目录")
    if baseline and baseline.get("binding") != binding:
        raise RemoteError("远端同步状态属于其他服务、设备或目录，请使用独立状态目录")
    return baseline_path, baseline, pending_path, pending


def finish(pending_path, journal, outgoing, files):
    candidates = journal["dictionaries"]
    confirmed = journal["confirmed_dictionaries"]
    for snapshot_path in outgoing:
        name = Path(snapshot_path).name.removesuffix(".userdb.txt")
        candidates.pop(name, None)
        confirmed.pop(name, None)
    for name in files:
        journal["configuration"].pop(name, None)
    if candidates or confirmed or journal["configuration"]:
        atomic_write(pending_path, json.dumps(journal, indent=2).encode())
    else:
        pending_path.unlink(missing_ok=True)


def save_baseline(
    path, binding, acknowledged, phrase, changes, dictionaries, names, application
):
    if changes:
        status = "updated"
    elif phrase.updates:
        status = "uploaded"
    else:
        status = "unchanged" if phrase.files else "disabled"
    record = {
        "binding": binding,
        "user": acknowledged["user"],
        "revision": acknowledged["revision"],
        "phrase_sync": status,
        "snapshot_transfer": "success" if names else "disabled",
        "configuration": {**phrase.base, **phrase.merged},
        "dictionaries": dictionaries,
        "dictionary_application": application,
    }
    atomic_write(path, json.dumps(record, indent=2).encode())
