"""Cloud transaction orchestration; transport and merge rules are separate."""

import hashlib
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from client.core.dictionary_format import component
from client.core.manifest import PHRASE, phrase_files
from client.storage.config_paths import safe_path
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write
from client.storage.snapshots import checked
from client.sync.authorization import fetch_authorized
from client.sync.exchange import exchange
from client.sync.journal import check_revision, finish, load, save_baseline
from client.sync.phrase import compare, read_phrase
from client.sync.snapshots import receive
from client.transport.http_transport import request
from client.transport.remote_errors import RemoteError
from client.transport.remote_errors import RevisionChanged as RevisionChanged
from client.transport.wire import decode as decode
from client.transport.wire import encode


def synchronize(
    config,
    scope,
    target,
    sync_dir,
    device,
    state,
    dry_run=False,
    transport=request,
    now=None,
    force=False,
    resolve=None,
    native=None,
    rotate=None,
):
    if not config["enabled"]:
        return "disabled"
    component(device)
    target, sync_dir, state = [
        Path(os.path.abspath(Path(p).expanduser())) for p in (target, sync_dir, state)
    ]
    if (
        sync_dir == target
        or sync_dir in target.parents
        or target / PHRASE in (sync_dir, *sync_dir.parents)
    ):
        raise ValueError("原生快照目录与 Rime 目录或短语冲突")
    for a, b in ((target, state), (state, sync_dir)):
        if a == b or a in b.parents or b in a.parents:
            raise ValueError("远端同步源、状态与 Rime 同步目录不能重叠")
    safe_path(target)
    checked(sync_dir, directory=True)
    safe_path(state)
    files = phrase_files(scope)
    names = scope["dictionaries"]["names"] if scope["dictionaries"]["enabled"] else []
    if not files and not names:
        return "disabled"

    if dry_run:
        print(
            f"远端同步计划: {len(files)} 个配置文件，{len(names)} 个词典；不联网或执行原生命令。",
            flush=True,
        )
        return "planned"
    now = time.time() if now is None else now
    key = hashlib.sha256(
        json.dumps(
            [
                {k: v for k, v in config.items() if k != "token"},
                scope,
                device,
                str(target),
                str(sync_dir),
            ],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with safe_path(state, "lock").open("a") as lock:
        lock_exclusive(lock)
        schedule_path = safe_path(state, "schedule.json")
        schedule = (
            json.loads(schedule_path.read_text(encoding="utf-8"))
            if schedule_path.exists()
            else {}
        )
        if (
            not force
            and not resolve
            and schedule.get("key") == key
            and now < schedule.get("next_attempt", 0)
        ):
            return "blocked" if schedule.get("error") else "not-due"
        binding = [config["url"], device, str(target), str(sync_dir)]
        baseline_path, baseline, pending_path, pending = load(state, binding)
        try:
            if files:
                read_phrase(target, device)
            if rotate:
                rotate()
            remote = fetch_authorized(
                config, transport, device, names, files, baseline, pending
            )
            phrase = compare(
                target, device, files, baseline, pending, remote, state, resolve
            )
            own_base = baseline.get("dictionaries", {})
            candidates = dict(pending.get("dictionaries", {}))
            # All config conflicts are detected before native commands or uploads.
            with tempfile.TemporaryDirectory(prefix="incoming-", dir=state) as temp:
                store = Path(temp)
                confirmed = receive(
                    remote, device, names, sync_dir, store, baseline, pending
                )
                # Native export may replace the only local copy of a confirmed
                # intermediate version. Keep its proof across subsequent PATCHes.
                journal = {
                    "binding": binding,
                    "user": remote["user"],
                    "base_revision": remote["revision"],
                    "configuration": pending.get("configuration", {}),
                    "dictionaries": candidates,
                    "confirmed_dictionaries": confirmed,
                }
                if confirmed and journal != pending:
                    atomic_write(pending_path, json.dumps(journal, indent=2).encode())
                if names:
                    outcome, outgoing = exchange(
                        sync_dir,
                        store,
                        device,
                        state / "dictionary-apply",
                        names=names,
                        native=native,
                        native_state=state.parent / "native-all",
                        return_outcome=True,
                    )
                else:
                    outgoing = {}
            exported = {
                Path(path).name.removesuffix(".userdb.txt"): encode(data)
                for path, data in outgoing.items()
            }
            acknowledged = commit(
                config,
                transport,
                remote,
                baseline,
                pending_path,
                journal,
                phrase,
                exported,
            )
            with phrase.apply(state) as (session, changes):
                application = (
                    outcome.application
                    if names
                    else {"mode": "snapshots-only", "names": []}
                )
                save_baseline(
                    baseline_path,
                    binding,
                    acknowledged,
                    phrase,
                    changes,
                    {**own_base, **exported},
                    names,
                    application,
                )
            finish(pending_path, journal, outgoing)
            schedule = {"key": key, "next_attempt": now + config["interval_seconds"]}
            atomic_write(schedule_path, json.dumps(schedule).encode())
            from client.maintenance.backup_retention import completed as complete_backup

            complete_backup(session)
            print(
                f"服务端同步完成，版本 {acknowledged['revision']}；短语与词典按启用范围处理。",
                flush=True,
            )
            return "synced"
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
            RemoteError,
        ) as exc:
            atomic_write(
                schedule_path,
                json.dumps(
                    {
                        "key": key,
                        "next_attempt": now + config["retry_seconds"],
                        "error": True,
                    }
                ).encode(),
            )
            if isinstance(exc, RemoteError):
                raise
            raise RemoteError("远端同步失败；本地修改及上次成功基线保留") from exc


def commit(
    config, transport, remote, baseline, pending_path, journal, phrase, exported
):
    device = remote["device"]
    remote_own = remote["dictionaries"].get(device, {})
    updates = phrase.updates
    candidates = journal["dictionaries"]
    dictionary_updates = {
        name: value for name, value in exported.items() if remote_own.get(name) != value
    }
    payload = {
        "base_revision": remote["revision"],
        "configuration": updates,
        "dictionaries": dictionary_updates,
    }
    if updates or dictionary_updates:
        phrase.recheck()
        candidates.update(dictionary_updates)
        journal["configuration"] = updates
        atomic_write(pending_path, json.dumps(journal, indent=2).encode())
        acknowledged = transport(config, "PATCH", payload)
        confirmed_files = acknowledged["configuration"]
        if not isinstance(confirmed_files, dict) or any(
            key not in confirmed_files or confirmed_files[key] != value
            for key, value in updates.items()
        ):
            raise RemoteError("服务端未确认短语提交，保留待确认状态")
        check_revision(acknowledged, baseline, journal)
        if (
            acknowledged["user"] != remote["user"]
            or acknowledged["device"] != device
            or any(
                acknowledged["dictionaries"].get(device, {}).get(k) != v
                for k, v in dictionary_updates.items()
            )
        ):
            raise RemoteError("服务端未确认本设备词典提交，保留待确认状态")
    else:
        acknowledged = remote
    return acknowledged
