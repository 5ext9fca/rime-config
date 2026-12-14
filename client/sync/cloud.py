"""Cloud transaction orchestration; transport and merge rules are separate."""

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from client.core.dictionary_format import component
from client.core.manifest import PHRASE, phrase_files
from client.storage.config_paths import safe_path
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write
from client.storage.snapshots import checked
from client.sync.transaction import run_round
from client.transport.api import RemoteClient
from client.transport.http_transport import request
from client.transport.remote_errors import RemoteError, RevisionChanged
from client.transport.wire import decode, encode

__all__ = [
    "RemoteError",
    "RevisionChanged",
    "decode",
    "encode",
    "request",
    "synchronize",
]


def synchronize(
    config,
    scope,
    target,
    sync_dir,
    device,
    state,
    dry_run=False,
    transport=None,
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
        try:
            session, revision = run_round(
                RemoteClient(config, transport),
                target,
                sync_dir,
                device,
                state,
                files=files,
                names=names,
                rotate=rotate,
                resolve=resolve,
                native=native,
            )
            schedule = {"key": key, "next_attempt": now + config["interval_seconds"]}
            atomic_write(schedule_path, json.dumps(schedule).encode())
            from client.maintenance.backup_retention import completed as complete_backup

            complete_backup(session)
            print(
                f"服务端同步完成，版本 {revision}；短语与词典按启用范围处理。",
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
