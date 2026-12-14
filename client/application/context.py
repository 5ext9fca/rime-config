"""Resolve and validate one round. Reload policies on every watch iteration."""

import contextlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from client.config.identity import load_identity
from client.config.paths import existing_target
from client.native.manager import FullNativeSync


@dataclass(frozen=True)
class CycleContext:
    target: Path
    state: Path
    device_config_path: Path
    device_id: Optional[str]
    sync_dir: Path
    store: Optional[Path]
    scope: dict
    automation: dict
    third_party: dict
    remote: dict = field(repr=False)
    native: Optional[FullNativeSync]
    backend: str
    dry_run: bool
    resources_only: bool
    check: bool
    adopt: bool

    @property
    def third_state(self):
        return self.state / "third-party"


def observe(args, target, state, device_config_path):
    existing_target(target)
    from client.config.manifest import load_scope

    project_scope = load_scope(args.sync_config)
    config_scope = project_scope["configuration"]
    scope = config_scope["files"]
    from client.config.automation import load as load_automation

    automation = load_automation(args.automation_config)
    if args.watch and not args.dry_run and automation["logs"]["enabled"]:
        from client.maintenance.logs import DailyLog

        if not isinstance(sys.stdout, DailyLog):
            sys.stdout = sys.stderr = DailyLog(state / "logs", automation["logs"])
        else:
            sys.stdout.policy = automation["logs"]
    from client.resources.policy import load_config

    third_party_config = load_config(
        args.third_party_config, scope + automation["deployment"]["watch_files"]
    )
    from client.transport.http_transport import load_remote

    remote_config = (
        {"enabled": False} if args.third_party_only else load_remote(args.remote_config)
    )
    identity = load_identity(device_config_path)
    device_id = args.device_id or identity.get("installation_id")
    if identity and args.device_id and args.device_id != identity["installation_id"]:
        raise ValueError(
            "--device-id 与私有设备配置不一致，请为另一设备指定独立 --device-config"
        )
    if identity:
        remote_config["token"] = identity["token"]
    if args.dictionary_store and not device_id:
        raise ValueError(
            "共享目录同步需要安装 ID，请先 rime-sync init 或指定 --device-id"
        )
    remote_active = remote_config["enabled"] and not args.third_party_only
    if remote_active and not identity:
        raise ValueError("请先运行 rime-sync init")
    if remote_active and not device_id:
        raise ValueError("服务端同步需要安装 ID，请先运行 rime-sync init")
    if remote_active and args.dictionary_store:
        raise ValueError("服务端模式与 --dictionary-store 共享目录模式不能同时启用")
    if (
        not remote_active
        and not args.third_party_only
        and not args.dictionary_store
        and (args.device_id or args.rime_sync_dir)
    ):
        raise ValueError("个人词典选项需要启用服务端同步或 --dictionary-store")
    native = None
    if (
        args.native_sync_all_command or args.weasel_deployer or args.native_sync_builtin
    ) and not args.third_party_only:
        if not device_id or not (remote_active or args.dictionary_store):
            raise ValueError("全量原生同步需要设备身份及远端或共享目录同步")
        from client.native.schedule import load_schedule
        from client.platforms.platform_execution import get_executor

        native = FullNativeSync(
            target,
            args.rime_sync_dir or target / "sync",
            device_id,
            args.sync_config,
            state / "native-all",
            command=args.native_sync_all_command,
            deployer=args.weasel_deployer,
            policy=load_schedule(args.native_sync_config),
            builtin=args.native_sync_builtin,
            executor=get_executor(),
        )
        if args.plan_json:
            import io

            with contextlib.redirect_stdout(io.StringIO()):
                project_scope = native.prepare(True)
        else:
            project_scope = native.prepare(args.dry_run)
    check = args.third_party_check
    adopt = args.adopt_third_party
    if (check or adopt) and not third_party_config["enabled"]:
        raise ValueError("请启用完整资源管理")
    backend = (
        "builtin"
        if args.native_sync_builtin
        else "weasel"
        if args.weasel_deployer
        else "command"
        if args.native_sync_all_command
        else "snapshots-only"
    )
    return CycleContext(
        target=target,
        state=state,
        device_config_path=device_config_path,
        device_id=device_id,
        sync_dir=args.rime_sync_dir or target / "sync",
        store=args.dictionary_store,
        scope=project_scope,
        automation=automation,
        third_party=third_party_config,
        remote=remote_config,
        native=native,
        backend=backend,
        dry_run=args.dry_run,
        resources_only=args.third_party_only,
        check=check,
        adopt=adopt,
    )
