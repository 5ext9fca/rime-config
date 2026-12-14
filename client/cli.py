"""Rime 个人数据同步与资源维护。"""

import argparse
import math
import os
import sys
from pathlib import Path
from client.project import POLICIES


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **kw):
        super().__init__(*args, allow_abbrev=False, **kw)


def build_parser():
    root = Parser(
        prog="rime-sync",
        description=__doc__,
        epilog="常用示例：rime-sync init · rime-sync plan --json · rime-sync service install --native-sync-builtin",
    )
    root.add_argument("--version", action="version", version="%(prog)s 1.1.0")
    commands = root.add_subparsers(dest="command", title="命令", required=True)

    def leaf(
        group,
        name,
        help_text,
        *,
        policies=(),
        preview=False,
        personal=False,
        interval=False,
        state=True,
    ):
        p = group.add_parser(name, help=help_text, description=help_text)
        p.add_argument(
            "--config-dir",
            type=Path,
            default=Path.home() / ".config/rime-sync",
            help="配置根目录，默认 ~/.config/rime-sync",
        )
        for key in (
            "target",
            "device_config",
            "paths_state",
            "paths_config",
            *policies,
        ):
            p.add_argument(
                "--" + key.replace("_", "-"),
                type=Path,
                help=POLICIES.get(
                    key,
                    {
                        "target": "Rime 实际目录",
                        "device_config": "设备身份文件",
                        "paths_state": "目标路径记忆",
                    }.get(key),
                ),
            )
        if state:
            p.add_argument("--state-dir", type=Path, help="运行状态和备份目录")
        if preview:
            p.add_argument("--dry-run", action="store_true", help="离线预览，不写入")
        if interval:
            p.add_argument(
                "--interval", type=float, default=5, help="循环间隔秒数，默认 5"
            )
        if personal:
            p.add_argument("--device-id")
            p.add_argument("--dictionary-store", type=Path)
            p.add_argument("--rime-sync-dir", type=Path)
            native = p.add_mutually_exclusive_group()
            native.add_argument(
                "--native-sync-builtin",
                action="store_true",
                help="使用平台内置全量同步",
            )
            native.add_argument("--native-sync-command", help="逐词典命令 JSON 数组")
            native.add_argument("--native-sync-all-command", help="全量命令 JSON 数组")
            native.add_argument("--weasel-deployer", type=Path, help="小狼毫部署程序")
        return p

    def group(name, desc):
        return commands.add_parser(name, help=desc, description=desc).add_subparsers(
            dest="action", required=True, title="操作"
        )

    resources = ("automation_config", "third_party_config", "sync_config")
    all_configs = resources + ("native_sync_config", "remote_config")
    p = leaf(
        commands,
        "init",
        "联网注册设备并启用同步",
        policies=("remote_config",),
        state=False,
    )
    p.add_argument("--server-url", help="HTTPS 服务地址")
    p.add_argument("--token-stdin", action="store_true", help="从标准输入读取注册令牌")
    p.add_argument("--device-id")
    p = leaf(
        commands,
        "migrate",
        "切换为直接同步 Rime 目录，执行前请停止旧服务",
        policies=("remote_config",),
        preview=True,
    )
    p.add_argument(
        "--from", dest="legacy", type=Path, help="从旧工作副本导入，默认迁移当前用户配置"
    )
    p.add_argument("--rime-sync-dir", type=Path)
    for name, desc in [
        ("run", "执行一轮工作流"),
        ("watch", "持续运行"),
        ("sync", "立即云同步并执行完整工作流"),
        ("plan", "离线预览工作流"),
    ]:
        p = leaf(
            commands,
            name,
            desc,
            policies=all_configs,
            preview=name in ("run", "sync"),
            personal=True,
            interval=name == "watch",
        )
        if name in ("watch", "plan"):
            p.add_argument("--resources-only", action="store_true")
        if name == "plan":
            p.add_argument("--json", action="store_true", help="输出 JSON 计划")
        else:
            p.add_argument(
                "--refresh-resources", action="store_true", help="首轮强制检查资源"
            )
        if name == "sync":
            p.add_argument(
                "--resolve", choices=["local", "remote"], help="显式解决短语冲突"
            )
        if name == "watch":
            p.add_argument("--sync-on-start", action="store_true")
    leaf(
        commands,
        "deploy",
        "立即部署实际 Rime 目录，不联网",
        policies=resources,
        preview=True,
    )
    target = group("target", "管理实际目录")
    for name, text in [
        ("discover", "发现并记忆目录"),
        ("rediscover", "忽略记忆重新发现"),
    ]:
        leaf(target, name, text, preview=True, state=False)
    res = group("resources", "管理第三方资源")
    leaf(res, "check", "联网暂存并列出差异", policies=resources)
    leaf(res, "adopt", "确认接管已检查的资源", policies=resources)
    leaf(
        res, "update", "按周期更新资源", policies=resources, preview=True
    ).add_argument("--force", action="store_true", help="忽略检查周期")
    service = group("service", "管理后台服务")
    leaf(
        service,
        "install",
        "安装或更新用户服务",
        policies=all_configs,
        personal=True,
        preview=True,
        interval=True,
    ).add_argument("--resources-only", action="store_true")
    service.add_parser("status", help="查询服务")
    service.add_parser("uninstall", help="卸载服务").add_argument(
        "--dry-run", action="store_true"
    )
    return root


def parse_args(argv=None):
    parser = build_parser()
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        parser.print_help()
        return None
    a = parser.parse_args(argv)
    for key in (
        "action",
        "native_sync_command",
        "native_sync_all_command",
        "weasel_deployer",
        "dictionary_store",
        "device_id",
        "rime_sync_dir",
        "resolve",
        "paths_state",
    ):
        vars(a).setdefault(key, None)
    for key in (
        "dry_run",
        "native_sync_builtin",
        "sync_on_start",
        "refresh_resources",
        "resources_only",
        "json",
        "force",
    ):
        vars(a).setdefault(key, False)
    if hasattr(a, "interval") and not (math.isfinite(a.interval) and a.interval > 0):
        parser.error("间隔必须为有限正数")
    if a.resources_only and any(
        (
            a.sync_on_start,
            a.device_id,
            a.dictionary_store,
            a.rime_sync_dir,
            a.native_sync_builtin,
            a.weasel_deployer,
            a.native_sync_command,
            a.native_sync_all_command,
        )
    ):
        parser.error("资源模式不能与个人同步参数组合")
    if a.resolve and a.dry_run:
        parser.error("预览不能解决冲突")
    a.watch = a.command == "watch"
    a.plan_json = a.json
    a.dry_run |= a.command == "plan"
    a.third_party_only = a.command == "resources" or a.resources_only
    a.third_party_check = a.command == "resources" and a.action == "check"
    a.adopt_third_party = a.command == "resources" and a.action == "adopt"
    if hasattr(a, "config_dir"):
        a.config_dir = Path(os.path.abspath(a.config_dir.expanduser()))
        a.device_config = (
            a.device_config
            if a.command == "migrate"
            else a.device_config or a.config_dir / "device.local.json"
        )
    return a


def main(argv=None):
    if os.name == "nt":
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8")
    args = parse_args(argv)
    if args is None:
        return 0
    from client.application.runtime import run
    from client.platforms.platform_execution import close_executors

    try:
        return run(args)
    finally:
        close_executors()
