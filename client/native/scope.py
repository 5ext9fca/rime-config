"""Full native sync policy shared by Windows and Unix clients.

The manifest is an additive superset of native user databases and snapshots.
Third-party/config backups created by Rime are never part of dictionary scope.
"""

import contextlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from client.config.manifest import load_scope
from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write
from client.storage.inventory import database_names, native_names
from client.storage.snapshots import checked


@dataclass(frozen=True)
class NativeScope:
    target: Path
    sync_dir: Path
    manifest: Path
    state: Path

    def prepare(self, dry_run=False):
        """Only add discovered names; never enable a disabled dictionary section."""
        with contextlib.ExitStack() as stack:
            if not dry_run:
                checked(self.state, directory=True).mkdir(parents=True, exist_ok=True)
                lock = stack.enter_context(checked(self.state / "scope.lock").open("a"))
                lock_exclusive(lock)
            original = self.manifest.read_bytes()
            scope = load_scope(self.manifest)
            if not scope["dictionaries"]["enabled"]:
                return scope
            discovered = native_names(self.target, self.sync_dir)
            current = scope["dictionaries"]["names"]
            added = sorted(discovered - set(current))
            combined = current + added
            if len({n.casefold() for n in combined}) != len(combined):
                raise ValueError("原生词典与清单存在大小写冲突")
            if added:
                scope["dictionaries"]["names"] = combined
                if not dry_run:
                    if self.manifest.read_bytes() != original:
                        raise ValueError("补齐原生范围期间清单已变化，请重试")
                    scope_backup = (
                        self.state / "scope-backups" / (uuid.uuid4().hex + ".json")
                    )
                    atomic_write(scope_backup, original)
                    atomic_write(
                        self.manifest,
                        (
                            json.dumps(scope, ensure_ascii=False, indent=2) + "\n"
                        ).encode(),
                    )
                    from client.maintenance.backup_retention import (
                        completed as complete_backup,
                    )

                    complete_backup(scope_backup)
                print(
                    "全量原生词典范围"
                    + ("计划补入: " if dry_run else "已补入: ")
                    + ", ".join(added),
                    flush=True,
                )
            return scope

    def check(self, names):
        actual = native_names(self.target, self.sync_dir)
        if not actual <= set(names):
            self.prepare()
            raise ValueError("原生词典范围在本轮变化；已补入清单，请对齐服务端后重试")
        scope = load_scope(self.manifest)["dictionaries"]
        if not scope["enabled"] or set(scope["names"]) != set(names):
            raise ValueError("词典清单在本轮变化，停止原生同步")
        return database_names(self.target)
