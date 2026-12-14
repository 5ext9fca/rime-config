from client.resources.policy import resource
from client.resources.review import review_candidate
from client.resources.staging import stage
from client.resources.state import read, write
from client.resources.transaction import publish, recover_locked
from client.storage.config_paths import safe_path
from client.storage.digests import sha


def update(
    cfg, target, state, executor, policy, deploy, force=False, check=False, adopt=False
):
    import time

    from client.resources.policy import RefreshError, fingerprint
    from client.storage.file_lock import lock_exclusive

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
            skip = check_schedule(
                cfg,
                target,
                state,
                deploy,
                idle,
                check,
                last,
                key,
                now,
                force or check or adopt,
            )
            if skip:
                return skip
            plan, expires = candidate(
                cfg, target, state, pending, key, now, force or check or adopt
            )
            changes = review_candidate(
                plan, target, pending, consent, review, receipt, check, adopt
            )
            if check:
                return "checked"
            result = apply_candidate(
                target, state, plan, changes, receipt, idle, pending, expires, deploy
            )
            if result != "deferred":
                pending.unlink(missing_ok=True)
                review.unlink(missing_ok=True)
                consent.unlink(missing_ok=True)
            later(
                30 if result == "deferred" else cfg["interval_seconds"],
                result == "deferred",
            )
            return result
        except RefreshError:
            later(cfg["retry_seconds"])
            raise
        except Exception as exc:
            later(cfg["retry_seconds"])
            pending.unlink(missing_ok=True)
            raise RefreshError("资源升级失败，保留备份并重试：" + str(exc)) from exc


def candidate(cfg, target, state, pending, key, now, refresh):
    plan = read(pending)
    if (
        refresh
        or plan.get("config") != key
        or plan.get("target") != str(target)
        or now >= plan.get("expires", 0)
    ):
        plan = stage(cfg, target, state)
    expires = plan.pop("expires", now + cfg["interval_seconds"])
    return plan, expires


def publish_when_idle(target, state, plan, deploy, idle):
    from client.maintenance.lock import maintenance_lock

    with maintenance_lock(target):
        if not idle():
            return "deferred"
        if any(sha(resource(target, n), True) != v for n, v in plan["before"].items()):
            raise ValueError("暂存后资源已变化")
        return publish(target, state, plan, deploy)


def check_schedule(cfg, target, state, deploy, idle, check, last, key, now, forced):
    if safe_path(state, "transaction.json").exists():
        if check:
            raise ValueError("请先恢复未完成事务")
        if not recover_locked(target, state, deploy, idle):
            return "deferred"
    if not cfg["enabled"]:
        return "disabled"
    if not forced and last.get("config") == key and now < last["next_attempt"]:
        return "waiting" if last.get("blocked") else "not-due"
    return None


def apply_candidate(
    target, state, plan, changes, receipt, idle, pending, expires, deploy
):
    if not changes:
        if any(sha(resource(target, n)) != v for n, v in plan["files"].items()):
            raise ValueError("资源与候选版本不一致")
        write(receipt, plan)
        result = "unchanged"
    else:
        result = (
            publish_when_idle(target, state, plan, deploy, idle)
            if idle()
            else "deferred"
        )
        if result == "deferred":
            write(pending, dict(plan, expires=expires))
    return result
