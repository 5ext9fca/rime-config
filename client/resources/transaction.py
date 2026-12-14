import re

from client.maintenance.lock import maintenance_lock
from client.resources.policy import resource, seed
from client.resources.state import read, write
from client.storage.config_paths import safe_path
from client.storage.digests import sha
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_stream


def pending(state):
    return safe_path(state, "transaction.json").exists()


def recover_locked(target, state, deploy, idle):
    """Caller holds the resource writer lock. Recheck idle after acquiring the frontend."""
    if pending(state) and idle():
        with maintenance_lock(target):
            if idle():
                recover(target, state, deploy)
    return not pending(state)


def resume(target, state, deploy, idle):
    if not pending(state):
        return True
    with safe_path(state, "lock").open("a") as stream:
        lock_exclusive(stream)
        return recover_locked(target, state, deploy, idle)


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
