"""Full native sync policy shared by Windows and Unix clients.

The manifest is an additive superset of native user databases and snapshots.
Third-party/config backups created by Rime are never part of dictionary scope.
"""

import json
import math
from pathlib import Path

from client.storage.snapshots import checked

DEFAULT_SCHEDULE = dict(
    interval_seconds=900, retry_seconds=900, idle_seconds=30, max_interval_seconds=3600
)


def load_schedule(path):
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != set(DEFAULT_SCHEDULE):
        raise ValueError("原生调度配置字段无效")
    for key, number in value.items():
        if type(number) not in (int, float) or not math.isfinite(number) or number <= 0:
            raise ValueError("原生调度周期必须为正数: " + key)
    if value["max_interval_seconds"] < value["interval_seconds"]:
        raise ValueError("原生最长导出间隔不能小于最小维护间隔")
    return value


def read_schedule(state, binding):
    path = checked(state / "schedule.json")
    schedule = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if schedule and schedule.get("binding") != binding:
        raise ValueError("原生调度状态属于其他入口或目录，请使用独立状态目录")
    if not schedule:
        if checked(state / "latest.json").exists():
            raise ValueError("原生调度状态缺失，请核对备份")
        schedule = {
            "binding": binding,
            "last_attempt": 0,
            "last_success": 0,
            "unsafe": False,
        }
    return path, schedule
