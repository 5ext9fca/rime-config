"""Resolve installation context and own the recurring execution loop."""

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

from client.project import configure


def run(args):
    try:
        if args.command == "service" and args.action in ("uninstall", "status"):
            from client.platforms.platform_execution import get_executor

            return get_executor().service(args.action, args, None)
        from client.config.paths import remember_target
        from client.sync.registration import initialize

        target, target_origin, paths_state, device_config_path = resolve_paths(args)
        prepare_policies(args, target)
        if args.command == "service":
            from client.platforms.platform_execution import get_executor

            return get_executor().service("install", args, args.config_dir, target)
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
            )
            remember_target(paths_state, target)
            return 0
        return run_at_target(
            args, target, target_origin, paths_state, device_config_path
        )
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        print(f"同步失败: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


def resolve_paths(args):
    from client.project import template

    paths_input = args.paths_config or args.config_dir / "paths.json"
    if not args.paths_config and not paths_input.exists():
        paths_input = template("paths.json")
    from client.config.identity import load_identity

    device_config_path = Path(os.path.abspath(args.device_config.expanduser()))
    identity = {} if args.command == "target" else load_identity(device_config_path)
    if args.command == "target" and args.action == "discover" and args.target is None:
        from client.config.identity import target_hint

        identity = {"target": target_hint(device_config_path)}
    from client.config.paths import (
        load_paths,
        resolve_target,
    )

    paths_config = load_paths(paths_input)
    paths_state = Path(
        os.path.abspath(
            (
                args.paths_state or device_config_path.parent / "paths.local.json"
            ).expanduser()
        )
    )
    if paths_state == device_config_path:
        raise ValueError("路径记忆文件不能与身份文件重叠")
    target, target_origin = resolve_target(
        paths_config,
        paths_state,
        args.target,
        identity.get("target"),
        args.command == "target" and args.action == "rediscover",
    )
    validate_locations(target, device_config_path, paths_state, args.config_dir)
    return target, target_origin, paths_state, device_config_path


def validate_locations(target, device_config_path, paths_state, config_dir):
    if target in device_config_path.parents:
        raise ValueError("设备身份不能放入实际 Rime 目录")
    if paths_state == target or target in paths_state.parents:
        raise ValueError("路径记忆文件不能放入实际 Rime 目录")
    if config_dir == target or target in config_dir.parents:
        raise ValueError("配置根目录不能位于 Rime 实际目录")


def prepare_policies(args, target):
    if args.command != "target":
        from client.project import POLICIES

        for key in POLICIES:
            custom = getattr(args, key, None)
            if custom and target in custom.expanduser().resolve().parents:
                raise ValueError("客户端策略和连接文件不能位于实际 Rime 目录")
        configure(args, create=not args.dry_run)


def run_cycles(args, target, state, device_config_path, logging):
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
                    logging=logging,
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


def run_at_target(args, target, target_origin, paths_state, device_config_path):
    from client.config.paths import remember_target

    key = hashlib.sha256(str(target).encode()).hexdigest()[:16]
    state = (
        args.state_dir or Path.home() / ".local/state/rime-config" / key
    ).expanduser()
    state = Path(os.path.abspath(state))
    if state == target or state in target.parents or target in state.parents:
        raise ValueError("状态目录不能与实际 Rime 目录重叠")
    if not args.dry_run:
        remember_target(paths_state, target)
    if not args.plan_json:
        print(
            f"实际 Rime 目录: {target}（{target_origin}）",
            flush=True,
        )
    if args.command == "deploy":
        from client.application.deployment_test import run

        return run(args, target, state)
    from client.maintenance.logs import watch_logging

    with watch_logging(args.watch, state) as logging:
        return run_cycles(args, target, state, device_config_path, logging)
