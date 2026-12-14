"""Publication decisions shared by both snapshot transports."""

import json
from dataclasses import dataclass

from client.storage.snapshots import checked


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
