"""Publication decisions shared by both snapshot transports."""

import json
from dataclasses import dataclass

from client.storage.file_lock import lock_exclusive
from client.storage.snapshots import checked, snapshots


@dataclass(frozen=True)
class NativeOutcome:
    application: dict
    publish_allowed: bool

    @classmethod
    def deferred(cls, reason, names, last_success=0):
        return cls(
            dict(
                mode="native-all",
                status="deferred",
                reason=reason,
                names=list(names),
                last_success_at=last_success,
            ),
            False,
        )


def snapshot_permission(state, names):
    """Never waive a failed native run when the next invocation omits its backend."""
    path = checked(state / "schedule.json")
    schedule = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if schedule.get("unsafe") is not False and (
        path.exists() or checked(state / "latest.json").exists()
    ):
        return NativeOutcome.deferred(
            "unverified-export", names, schedule.get("last_success", 0)
        )
    return NativeOutcome(dict(mode="snapshots-only", names=list(names)), True)


def capture_exports(state, sync_dir, device, names, outcome, dry_run):
    """Freeze validated bytes under the native writer lock before either transport publishes."""

    def capture():
        permission = snapshot_permission(state, names or [])
        if outcome is None or (outcome.publish_allowed and not permission.publish_allowed):
            decision = permission
        else:
            decision = outcome
        if not decision.publish_allowed:
            return decision, {}
        return decision, snapshots(sync_dir, [device], names)

    if dry_run:
        return capture()
    checked(state, directory=True).mkdir(parents=True, exist_ok=True, mode=0o700)
    with checked(state / "native.lock").open("a") as stream:
        lock_exclusive(stream)
        return capture()
