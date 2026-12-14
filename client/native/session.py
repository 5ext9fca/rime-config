"""One native execution and its durable completion evidence."""

import json
import time
import uuid
from pathlib import Path

from client.core.receipts import native_receipt
from client.storage.filesystem import atomic_write
from client.storage.inventory import native_names
from client.storage.snapshots import snapshots


def execute_session(manager, names, expected):
    session = manager.state / "runs" / uuid.uuid4().hex
    session.mkdir(parents=True)
    # Snapshot backups are safe while Rime is live; never copy live DBs.
    before = snapshots(manager.sync_dir, [manager.device], names)
    for key, data in before.items():
        atomic_write(session / "before" / key, data)
    result = {"status": "running", "mode": "native-all", "names": sorted(expected)}
    atomic_write(session / "result.json", json.dumps(result).encode())
    try:
        current = manager.check(names)
        if not current <= expected:
            raise ValueError("原生数据库范围变化，请重新核对授权")
        evidence = manager.executor.native(
            argv=manager.argv,
            deployer=manager.deployer,
            target=manager.target,
            sync_dir=manager.sync_dir,
            device=manager.device,
            names=expected,
            session=session,
            idle_seconds=manager.policy["idle_seconds"],
        )
        native_receipt(evidence, expected)
        if evidence.get("status") == "deferred":
            result.update(status="deferred", completed_at=time.time())
            return result
        manager.check(names)
        exported = snapshots(manager.sync_dir, [manager.device], names)
        if not expected <= {Path(k).name.removesuffix(".userdb.txt") for k in exported}:
            raise ValueError("原生同步缺少本机导出快照")
        # /sync only merges dictionaries which have a native database.
        pending = native_names(manager.target, manager.sync_dir) - expected
        if pending:
            raise ValueError(
                "以下快照尚无本机用户数据库，不能宣称已导入: "
                + ", ".join(sorted(pending))
            )
        result.update(status="success", completed_at=time.time(), evidence=evidence)
        print("原生全量同步完成: " + ", ".join(sorted(expected)), flush=True)
        return result
    except BaseException as exc:
        reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        result.update(status="failed", completed_at=time.time(), error=reason)
        print("原生全量同步未完成: " + reason, flush=True)
        raise
    finally:
        atomic_write(
            session / "result.json",
            json.dumps(result, ensure_ascii=False, indent=2).encode(),
        )
        atomic_write(
            manager.state / "latest.json",
            json.dumps(result, ensure_ascii=False, indent=2).encode(),
        )
