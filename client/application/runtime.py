"""Resolve installation context and own the recurring execution loop."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
from client.project import configure


def run(args):
    try:
        if args.command == "service" and args.action in ("uninstall", "status"):
            from client.services.service import manage

            return manage(args.action, args, None)
        if args.command == "migrate":
            from client.application.migration import migrate

            return migrate(args)
        source = args.config_dir / "config"
        from client.project import template

        paths_input = args.paths_config or args.config_dir / "paths.json"
        if not args.paths_config and not paths_input.exists():
            paths_input = template("paths.json")
        from client.config.identity import load_identity, initialize

        device_config_path = Path(os.path.abspath(args.device_config.expanduser()))
        if (
            device_config_path == source
            or device_config_path in source.parents
            or source in device_config_path.parents
        ):
            raise ValueError("私有设备配置不能放入待同步的 config/ 目录")
        identity = load_identity(device_config_path)
        from client.config.paths import (
            load_paths,
            resolve_target,
            remember_target,
            existing_target,
        )

        paths_config = load_paths(paths_input)
        paths_state = Path(
            os.path.abspath(
                (
                    args.paths_state or device_config_path.parent / "paths.local.json"
                ).expanduser()
            )
        )
        if (
            paths_state == source
            or paths_state in source.parents
            or source in paths_state.parents
            or paths_state == device_config_path
        ):
            raise ValueError("路径记忆文件不能与配置源或设备身份文件重叠")
        target, target_origin = resolve_target(
            paths_config,
            paths_state,
            args.target,
            identity.get("target"),
            args.command == "target" and args.action == "rediscover",
        )
        if target == source or target in source.parents or source in target.parents:
            raise ValueError("实际 Rime 目录不能与短语目录重叠")
        if paths_state == target or target in paths_state.parents:
            raise ValueError("路径记忆文件不能放入实际 Rime 目录")
        if args.config_dir == target or target in args.config_dir.parents:
            raise ValueError("配置根目录不能位于 Rime 实际目录")
        if args.command != "target":
            configure(args, create=not args.dry_run)
        if args.command == "service":
            from client.services.service import manage

            return manage("install", args, args.config_dir, target)
        if args.command == "target":
            if not args.dry_run:
                remember_target(paths_state, target)
            print(f"实际配置目录: {target}（{target_origin}）", flush=True)
            return 0
        if args.command == "init":
            if args.remote_config.expanduser().resolve() == paths_state.resolve():
                raise ValueError("路径记忆不能与连接文件冲突")
            initialize(
                device_config_path,
                target,
                args.device_id,
                args.token_stdin,
                remote_path=args.remote_config,
                server_url=args.server_url,
                source=source,
            )
            remember_target(paths_state, target)
            return 0
        key = hashlib.sha256(str(target).encode()).hexdigest()[:16]
        state = (
            args.state_dir or Path.home() / ".local/state/rime-config" / key
        ).expanduser()
        state = Path(os.path.abspath(state))
        if state == source or state in source.parents or source in state.parents:
            raise ValueError("状态目录不能与短语目录重叠")
        if state == target or state in target.parents or target in state.parents:
            raise ValueError("状态目录不能与实际 Rime 目录重叠")
        if not args.dry_run:
            remember_target(paths_state, target)
        if not args.plan_json:
            print(
                f"短语源: {source / 'custom_phrase.txt'}\n目标: {target}（{target_origin}）",
                flush=True,
            )
        if args.command == "deploy":
            from client.application.deployment_test import run

            return run(args, target, state, source)
        force_refresh = args.force or args.refresh_resources
        force_remote = args.command == "sync" or args.sync_on_start
        resolution = args.resolve
        from client.application.workflow import run_cycle

        if args.watch:
            from client.storage.config_paths import safe_path
            from client.storage.file_lock import lock_exclusive

            safe_path(state)
            state.mkdir(parents=True, exist_ok=True, mode=0o700)
            with safe_path(state, "watch.lock").open("a") as stream:
                lock_exclusive(stream)
                while True:
                    run_cycle(
                        args,
                        target,
                        state,
                        device_config_path,
                        force_refresh,
                        force_remote,
                        resolution,
                    )
                    force_refresh = force_remote = False
                    resolution = None
                    time.sleep(args.interval)
        return run_cycle(
            args,
            target,
            state,
            device_config_path,
            force_refresh,
            force_remote,
            resolution,
        )
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"同步失败: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0
