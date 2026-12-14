"""Offline relocation of a single installed client's inputs and source bindings."""

from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import os
import sys
import subprocess
import plistlib

from client.config.identity import load_identity, installation_id
from client.config.paths import load_paths, resolve_target, platform_key
from client.config.automation import load as automation
from client.core.scope import load_scope
from client.maintenance.native_sync import load_schedule
from client.providers.third_party import load_config
from client.project import POLICIES
from client.storage.config_paths import safe_path
from client.storage.filesystem import atomic_write
from client.storage.file_lock import lock_exclusive
from client.transport.http_transport import load_remote


def absolute(p):
    return Path(os.path.abspath(p.expanduser()))


def encoded(value):
    return json.dumps(value, ensure_ascii=False, indent=2).encode()


def stopped(old):
    if sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents/local.rime-config.plist"
        if plist.exists() and str(old / "rime.py") in plistlib.loads(
            plist.read_bytes()
        ).get("ProgramArguments", []):
            if (
                subprocess.run(
                    ["launchctl", "print", f"gui/{os.getuid()}/local.rime-config"],
                    capture_output=True,
                    timeout=10,
                ).returncode
                == 0
            ):
                raise ValueError("请先停止旧服务")
    elif sys.platform == "win32":
        probe = "Get-ScheduledTask | Where-Object { $_.TaskName -like 'rime-config-*' -and $_.State -eq 'Running' } | Select-Object -ExpandProperty TaskName"
        if subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-Command", probe], timeout=30
        ).strip():
            raise ValueError("请先停止旧服务")
    elif sys.platform.startswith("linux") and os.environ.get(
        "DBUS_SESSION_BUS_ADDRESS"
    ):
        if (
            subprocess.run(
                ["systemctl", "--user", "is-active", "rime-config.service"],
                capture_output=True,
                timeout=10,
            ).returncode
            == 0
        ):
            raise ValueError("请先停止旧服务")


def migrate(args):
    old = absolute(args.legacy)
    new = args.config_dir
    safe_path(old)
    if not old.is_dir():
        raise ValueError("旧工作副本不存在")
    paths = absolute(args.paths_config or old / "paths.json")
    memory = absolute(args.paths_state or old / "paths.local.json")
    device = absolute(args.device_config or old / "device.local.json")
    identity = load_identity(device)
    if not identity:
        raise ValueError("迁移需要旧设备身份")
    target, _ = resolve_target(
        load_paths(paths), memory, args.target, identity["target"]
    )
    if (
        str(target) != identity["target"]
        or installation_id(target) != identity["installation_id"]
    ):
        raise ValueError("安装 ID 或设备目标不一致")
    key = hashlib.sha256(str(target).encode()).hexdigest()[:16]
    state = absolute(args.state_dir or Path.home() / ".local/state/rime-config" / key)
    sync = absolute(args.rime_sync_dir or target / "sync")
    for root in (state, new, target):
        safe_path(root)
    for a, b in (
        (old, new),
        (new, state),
        (new, target),
        (state, target),
        (old / "config", state),
        (new, sync),
    ):
        if a == b or a in b.parents or b in a.parents:
            raise ValueError("迁移目录存在重叠")
    backup = state / "cli-migration"
    done = safe_path(backup, "completed.json")
    binding = [str(old), str(new), str(target), identity["installation_id"]]
    if done.exists():
        if (
            json.loads(done.read_bytes()) != binding
            or not (new / "device.local.json").exists()
        ):
            raise ValueError("已有不同迁移记录或目标缺失")
        print("此设备已完成迁移。")
        return 0
    if not args.dry_run:
        stopped(old)
    with ExitStack() as stack:
        if not args.dry_run:
            for name in (
                "lock",
                "watch.lock",
                "remote/lock",
                "token/lock",
                "native-all/scope.lock",
                "native-all/native.lock",
                "third-party/lock",
                "deployment/lock",
            ):
                path = safe_path(state, name)
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                lock_exclusive(stack.enter_context(path.open("a")))
        if (state / "third-party/transaction.json").exists() or device.with_name(
            device.name + ".pending.local.json"
        ).exists():
            raise ValueError("请先恢复未完成的升级或注册")
        if args.remote_config is None and (old / "remote.local.json").exists():
            raise ValueError("存在备用连接，请用 --remote-config 明确选择原连接")
        sources = {n: old / n for n in POLICIES.values()}
        sources.update(
            {
                "remote.json": absolute(args.remote_config or old / "remote.json"),
                "paths.json": paths,
                "device.local.json": device,
            }
        )
        phrase = "config/custom_phrase.txt"
        if safe_path(old, phrase).exists():
            sources[phrase] = old / phrase
        elif safe_path(new, phrase).exists():
            raise ValueError("目标已有其他短语源")
        for p in sources.values():
            safe_path(p.parent, p.name)
        remote = load_remote(sources["remote.json"])
        policy = automation(sources["automation.json"])
        scope = load_scope(sources["sync-manifest.json"])
        load_config(
            sources["third-party.json"],
            policy["deployment"]["watch_files"] + scope["configuration"]["files"],
        )
        load_schedule(sources["native-sync.json"])
        data = {n: p.read_bytes() for n, p in sources.items()}
        mem = (
            json.loads(memory.read_bytes())
            if safe_path(memory.parent, memory.name).exists()
            else dict(version=1, targets={})
        )
        mem["targets"][platform_key()] = str(target)
        data["paths.local.json"] = encoded(mem)
        writes = {}
        for name, value in data.items():
            dest = safe_path(new, name)
            if not dest.exists():
                writes[dest] = value
            elif dest.read_bytes() != value:
                raise ValueError("目标已有不同内容：" + name)
        original = {}
        journal = safe_path(backup, "pending.json")
        pending = json.loads(journal.read_bytes()) if journal.exists() else None
        expected = dict(
            binding=binding,
            files={n: hashlib.sha256(v).hexdigest() for n, v in data.items()},
        )
        if pending and expected != pending:
            raise ValueError("上次迁移后源文件已变更，请核对备份")
        for name in ("manifest.json", "remote/baseline.json", "remote/pending.json"):
            path = safe_path(state, name)
            if not path.exists():
                continue
            raw = path.read_bytes()
            value = json.loads(raw)
            if name == "manifest.json":
                if value["target"] != str(target):
                    raise ValueError("应用目标不一致")
                previous = value["source"]
                value["source"] = str(new / "config")
            else:
                b = value["binding"]
                if len(b) != 4 or [b[0], b[1], b[3]] != [
                    remote["url"],
                    identity["installation_id"],
                    str(sync),
                ]:
                    raise ValueError("远端绑定不一致")
                previous = b[2]
                b[2] = str(new / "config")
            if previous == str(new / "config") and pending:
                continue
            if previous != str(old / "config"):
                raise ValueError("短语源绑定不一致")
            original[path] = raw
            writes[path] = encoded(value)
        print(f"迁移 {old} → {new}，配置 {len(data)} 项，更新绑定 {len(original)} 项。")
        if args.dry_run:
            return 0
        for path, raw in original.items():
            dst = safe_path(backup, path.relative_to(state).as_posix())
            if not dst.exists():
                atomic_write(dst, raw)
            elif dst.read_bytes() != raw:
                raise ValueError("迁移备份与源状态不符")
        atomic_write(journal, encoded(expected))
        applied = []
        try:
            for dest, raw in writes.items():
                if dest in original:
                    if dest.read_bytes() != original[dest]:
                        raise ValueError("状态发生变化")
                elif dest.exists():
                    raise ValueError("目标发生变化")
                atomic_write(dest, raw)
                applied.append(dest)
            from client.core.configuration import observe_configuration

            observe_configuration(
                new / "config", target, state, scope["configuration"]["files"], True
            )
            atomic_write(done, encoded(binding))
        except BaseException:
            for dest in reversed(applied):
                if dest.read_bytes() != writes[dest]:
                    continue
                if dest in original:
                    atomic_write(dest, original[dest])
                else:
                    dest.unlink()
            raise
        journal.unlink()
        print("迁移完成，旧文件已保留。")
        return 0
