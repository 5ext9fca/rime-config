"""Deploy changed resources with durable retries and explicit completion evidence."""

import hashlib
import json
import time
import uuid
from pathlib import Path

from client.maintenance.lock import maintenance_lock
from client.resources.policy import names as resource_names
from client.storage.config_paths import safe_path
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write


def observed_files(scope, policy, third):
    return (
        policy["watch_files"]
        + (scope["files"] if scope["enabled"] else [])
        + (resource_names(third) if third["enabled"] else [])
    )


def fingerprint(target, names):
    from client.storage.digests import sha

    values = []
    for name in sorted(set(names)):
        p = safe_path(target, name, resource=True)
        values.append([name, sha(p)])
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def deploy(
    target,
    names,
    state,
    policy,
    executor,
    dry_run=False,
    now=None,
    force=False,
    transaction=False,
):
    if not policy["enabled"] or not names:
        return "disabled"
    target = Path(target)
    state = Path(state)
    safe_path(state)
    value = fingerprint(target, names)
    if dry_run:
        return "planned"
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with maintenance_lock(target), safe_path(state, "lock").open("a") as lock:
        lock_exclusive(lock)
        if value != fingerprint(target, names):
            raise ValueError("Resources changed before deployment")
        path = safe_path(state, "deployment.json")
        record = json.loads(path.read_text()) if path.exists() else {}
        if record.get("target", str(target)) != str(target):
            raise ValueError("Deployment state target mismatch")
        if (
            not (force or transaction)
            and record.get("fingerprint") == value
            and record.get("status") == "success"
        ):
            return "unchanged"
        now = time.time() if now is None else now
        # Retry backoff belongs to unfinished work, not a successful deployment
        # followed by a new configuration change.
        if (
            not (force or transaction)
            and record.get("status") != "success"
            and now < record.get("retry_at", 0)
        ):
            return "deferred"
        session = state / "runs" / uuid.uuid4().hex
        session.mkdir(parents=True, mode=0o700)
        record = {
            "target": str(target),
            "status": "running",
            "retry_at": now + policy["retry_seconds"],
            "session": session.name,
            "requested_fingerprint": value,
        }
        atomic_write(path, json.dumps(record).encode())
        phase = "frontend"
        try:
            result = (
                executor.deploy(target, policy, session, immediate=True)
                if force
                else executor.deploy(target, policy, session)
            )
            save_receipt(session, result)
            phase = "resource-recheck"
            actual = (
                fingerprint(target, names) if result["status"] == "success" else value
            )
            if result["status"] == "success" and actual != value:
                raise ValueError("Resources changed during deployment")
            merge_receipt(record, result)
            if result["status"] == "success":
                record.update(fingerprint=value, completed_at=time.time())
            else:
                record["retry_at"] = now + min(30, policy["retry_seconds"])
            atomic_write(path, json.dumps(record).encode())
            return result["status"]
        except BaseException as exc:
            record.update(
                status="failed", failure_phase=phase, error_type=type(exc).__name__
            )
            atomic_write(path, json.dumps(record).encode())
            raise


def merge_receipt(record, result):
    """Keep adapter evidence separate from scheduling and binding fields."""
    record.update(
        {
            key: result[key]
            for key in (
                "status",
                "reason",
                "pid",
                "frontend_pid",
                "input_service_probe",
                "log",
                "task_summary",
            )
            if key in result
        }
    )


def save_receipt(session, result):
    if not isinstance(result, dict) or result.get("status") not in (
        "success",
        "deferred",
    ):
        raise ValueError("无效的部署结果")
    atomic_write(session / "receipt.json", json.dumps(result).encode())
