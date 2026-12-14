"""Exchange Rime-owned text snapshots, never live userdb files or third-party data."""

import contextlib
import os
import time
import uuid
from pathlib import Path

from client.core.dictionary_format import component
from client.core.dictionary_format import validate_snapshot as validate_snapshot
from client.native.outcome import NativeOutcome, capture_exports
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write
from client.storage.snapshots import checked, snapshots


def exchange(
    sync_dir,
    store,
    device,
    state,
    dry_run=False,
    names=None,
    native=None,
    *,
    native_state=None,
    return_outcome=False,
):
    """Pull other devices, let Rime merge/export, then publish only this device."""
    component(device)
    if names is not None:
        for name in names:
            component(name)
        if not names:
            return 0, 0
    sync_dir, store, state = exchange_paths(sync_dir, store, state)
    if native and not isinstance(native, NativeOutcome) and not dry_run:
        native.check(names)
    with contextlib.ExitStack() as stack:
        if not dry_run:
            state.mkdir(parents=True, exist_ok=True, mode=0o700)
            lock = stack.enter_context(checked(state / "lock").open("a"))
            lock_exclusive(lock)
        incoming = preflight(sync_dir, store, device, names)
        session = (
            state
            / "backups"
            / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        )

        pulled = transfer(session, dry_run, incoming, sync_dir, "pull")
        outcome, outgoing = collect_exports(
            native,
            native_state or state.parent / "native-all",
            sync_dir,
            device,
            names,
            dry_run,
        )
        pushed = transfer(session, dry_run, outgoing, store, "push")
        report_transfer(outcome, outgoing, native, pulled)
        if not dry_run:
            from client.maintenance.backup_retention import completed as complete_backup

            complete_backup(session)
        if return_outcome:
            return outcome, outgoing
        return pulled, pushed


def transfer(session, dry_run, files, destination, direction):
    planned = []
    for name, data in files.items():
        target = checked(destination / name)
        if target.exists() and target.read_bytes() == data:
            continue
        planned.append((name, target, data))
    for name, target, data in planned:
        print(f"dictionary-{direction}\t{name}", flush=True)
        if not dry_run:
            if target.exists():
                backup = checked(session / direction / name)
                atomic_write(backup, target.read_bytes())
            atomic_write(target, data)
    return len(planned)


def collect_exports(native, state, sync_dir, device, names, dry_run):
    if isinstance(native, NativeOutcome):
        outcome = native
    elif native and not dry_run:
        native.run(names)
        outcome = NativeOutcome(
            getattr(native, "application", {}), native.publish_allowed
        )
    else:
        outcome = None
    return capture_exports(
        state,
        sync_dir,
        device,
        names,
        outcome,
        dry_run,
    )


def exchange_paths(sync_dir, store, state):
    sync_dir, store, state = [
        Path(os.path.abspath(p.expanduser()))
        for p in map(Path, (sync_dir, store, state))
    ]
    for root in (sync_dir, store, state):
        checked(root, directory=True)
    roots = (sync_dir, store, state)
    for i, a in enumerate(roots):
        for b in roots[i + 1 :]:
            if a == b or a in b.parents or b in a.parents:
                raise ValueError("词典同步目录、交换目录和状态目录不能重叠")
    return roots


def preflight(sync_dir, store, device, names):
    devices = (
        [p.name for p in store.iterdir() if p.name != device and p.is_dir()]
        if store.exists()
        else []
    )
    incoming = snapshots(store, devices, names)
    outgoing = snapshots(sync_dir, [device], names)
    # Preflight both directions before touching either side.
    for name in incoming:
        checked(sync_dir / name)
    for name in outgoing:
        checked(store / name)
    return incoming


def report_transfer(outcome, outgoing, native, pulled):
    if not outcome.publish_allowed:
        print("本机词典尚未通过原生验证，暂缓发布。", flush=True)
    elif not outgoing and not native:
        print("个人词典尚无本机快照：请在 Rime 中执行“同步用户资料”。", flush=True)
    elif not native and pulled:
        print(
            "已接收快照：请在 Rime 中执行“同步用户资料”以合并词条和词频。",
            flush=True,
        )
