"""Full native sync policy shared by Windows and Unix clients.

The manifest is an additive superset of native user databases and snapshots.
Third-party/config backups created by Rime are never part of dictionary scope.
"""

import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from client.core.dictionary_format import component
from client.core.plans import maintenance
from client.core.receipts import native_receipt
from client.native.schedule import DEFAULT_SCHEDULE, read_schedule
from client.native.scope import NativeScope
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write, is_link
from client.storage.inventory import native_names
from client.storage.snapshots import checked, snapshots


class FullNativeSync:
    def __init__(
        self,
        target,
        sync_dir,
        device,
        manifest,
        state,
        command=None,
        deployer=None,
        policy=None,
        builtin=False,
        *,
        executor,
    ):
        self.target, self.sync_dir, self.manifest, self.state = [
            Path(os.path.abspath(p)) for p in (target, sync_dir, manifest, state)
        ]
        self.device = component(device)
        self.command, self.deployer = command, deployer
        self.builtin = builtin
        self.executor = executor
        self.scope = NativeScope(self.target, self.sync_dir, self.manifest, self.state)
        if builtin and self.executor.platform not in ("linux", "macos"):
            raise ValueError("内置全量同步目前支持 Fcitx5 Linux 与 macOS 鼠须管")
        self.argv = None
        self.policy = dict(DEFAULT_SCHEDULE if policy is None else policy)
        self.publish_allowed = True
        self.application = {"mode": "native-all", "status": "not-run"}
        if sum(map(bool, (command, deployer, builtin))) != 1:
            raise ValueError("全量原生同步须选择一个平台入口")
        if command:
            argv = json.loads(command)
            if (
                not isinstance(argv, list)
                or not argv
                or not all(
                    isinstance(x, str) and x and "{dictionary}" not in x for x in argv
                )
                or not Path(argv[0]).is_absolute()
            ):
                raise ValueError(
                    "全量原生同步命令须为绝对程序路径的 JSON 数组，不含 {dictionary}"
                )
            self.argv = argv
        for path in (self.state, self.manifest):
            if (
                path == self.target
                or self.target in path.parents
                or path == self.sync_dir
                or self.sync_dir in path.parents
            ):
                raise ValueError("清单与状态不能放入原生目标或同步目录")

    def prepare(self, dry_run=False):
        return self.scope.prepare(dry_run)

    def check(self, names):
        return self.scope.check(names)

    def fingerprint(self, names):
        # Only stat live database files. Never read/copy an active database.
        records = []
        for path in sorted(self.target.iterdir()):
            if ".userdb" not in path.name:
                continue
            for item in sorted(path.rglob("*")) if path.is_dir() else [path]:
                if is_link(item):
                    raise ValueError("原生数据库内部不能含重解析路径")
                stat = item.stat()
                records.append(
                    (str(item.relative_to(self.target)), stat.st_size, stat.st_mtime_ns)
                )
        devices = (
            [p.name for p in self.sync_dir.iterdir() if p.is_dir()]
            if self.sync_dir.exists()
            else []
        )
        files = snapshots(self.sync_dir, devices, names)
        records.extend(
            (key, hashlib.sha256(data).hexdigest())
            for key, data in sorted(files.items())
        )
        return hashlib.sha256(json.dumps([sorted(names), records]).encode()).hexdigest()

    def observe_idle(self):
        return self.executor.observe_idle(
            self.policy["idle_seconds"], delegated=self.argv is not None
        )

    def read_schedule(self):
        binding = [
            str(self.target),
            str(self.sync_dir),
            self.device,
            self.command,
            str(self.deployer),
        ]
        if self.builtin:
            binding.append("builtin:" + self.executor.platform)
        return read_schedule(self.state, binding)

    def preview(self, names):
        _, schedule = self.read_schedule()
        return maintenance(
            self.executor.platform,
            self.policy,
            schedule,
            self.fingerprint(names),
            time.time(),
        )

    def run(self, names, now=None):
        expected = self.check(names)
        self.state.mkdir(parents=True, exist_ok=True)
        lock_path = checked(self.state / "native.lock")
        with lock_path.open("a") as lock:
            lock_exclusive(lock)
            real_clock = now is None
            now = time.time() if real_clock else now
            path, schedule = self.read_schedule()
            fingerprint = self.fingerprint(names)
            self.publish_allowed = not schedule.get("unsafe", False)
            last_success = schedule.get("last_success", 0)
            plan = maintenance(
                self.executor.platform, self.policy, schedule, fingerprint, now
            )
            if plan["steps"][0]["action"] == "observe":
                plan = maintenance(
                    self.executor.platform,
                    self.policy,
                    schedule,
                    fingerprint,
                    now,
                    self.observe_idle().state,
                )
            decision = plan["steps"][0]
            atomic_write(self.state / "plan.json", json.dumps(plan).encode())
            if decision["action"] != "execute":
                reason = decision["reason"]
                status = "unchanged" if decision["action"] == "skip" else "deferred"
                self.application = {
                    "mode": "native-all",
                    "status": status,
                    "reason": reason,
                    "names": list(names),
                    "last_success_at": last_success,
                }
                atomic_write(path, json.dumps(schedule).encode())
                atomic_write(
                    self.state / "application.json",
                    json.dumps(self.application).encode(),
                )
                print("原生维护跳过: " + reason, flush=True)
                return self.application
            previous = dict(schedule)
            schedule.update(last_attempt=now, unsafe=True)
            atomic_write(path, json.dumps(schedule).encode())
            self.publish_allowed = False
            try:
                result = self.execute(names, expected)
                if result["status"] == "deferred":
                    # A Unix wrapper may only report deferred before invoking
                    # native sync; preserve earlier failure quarantine.
                    schedule = previous
                    self.publish_allowed = not schedule.get("unsafe", False)
                    self.application = {
                        "mode": "native-all",
                        "status": "deferred",
                        "reason": "input-active",
                        "names": list(names),
                        "last_success_at": last_success,
                    }
                else:
                    completed = time.time() if real_clock else now
                    schedule.update(
                        last_attempt=completed,
                        last_success=completed,
                        fingerprint=self.fingerprint(names),
                        unsafe=False,
                    )
                    self.publish_allowed = True
                    self.application = {
                        "mode": "native-all",
                        "status": "success",
                        "names": list(names),
                        "last_success_at": completed,
                    }
                atomic_write(path, json.dumps(schedule).encode())
                atomic_write(
                    self.state / "application.json",
                    json.dumps(self.application).encode(),
                )
                return self.application
            except BaseException:
                self.application = {
                    "mode": "native-all",
                    "status": "failed",
                    "names": list(names),
                    "last_success_at": last_success,
                }
                atomic_write(
                    self.state / "application.json",
                    json.dumps(self.application).encode(),
                )
                raise

    def execute(self, names, expected):
        session = self.state / "runs" / uuid.uuid4().hex
        session.mkdir(parents=True)
        # Snapshot backups are safe while Rime is live; never copy live DBs.
        before = snapshots(self.sync_dir, [self.device], names)
        for key, data in before.items():
            atomic_write(session / "before" / key, data)
        if self.builtin or self.deployer:
            # Include scoped remote-only names in bootstrap and native completion
            # evidence; command wrappers retain their existing contract.
            expected = expected | native_names(self.target, self.sync_dir)
        if not expected <= set(names):
            self.prepare()
            raise ValueError("原生词典范围在本轮变化，请重新核对授权")
        result = {"status": "running", "mode": "native-all", "names": sorted(expected)}
        atomic_write(session / "result.json", json.dumps(result).encode())
        try:
            current = self.check(names)
            if not current <= expected:
                raise ValueError("原生数据库范围变化，请重新核对授权")
            evidence = self.executor.native(
                argv=self.argv,
                deployer=self.deployer,
                target=self.target,
                sync_dir=self.sync_dir,
                device=self.device,
                names=expected,
                session=session,
                idle_seconds=self.policy["idle_seconds"],
            )
            native_receipt(evidence, expected)
            if evidence.get("status") == "deferred":
                result.update(status="deferred", completed_at=time.time())
                return result
            self.check(names)
            exported = snapshots(self.sync_dir, [self.device], names)
            if not expected <= {
                Path(k).name.removesuffix(".userdb.txt") for k in exported
            }:
                raise ValueError("原生同步缺少本机导出快照")
            # /sync only merges dictionaries which have a native database.
            pending = native_names(self.target, self.sync_dir) - expected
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
                self.state / "latest.json",
                json.dumps(result, ensure_ascii=False, indent=2).encode(),
            )
