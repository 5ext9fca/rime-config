"""Rime 同步服务本地管理。"""

import argparse
import os
import sqlite3
import sys
from pathlib import Path

from server.management import backup as backup_worker
from server.management import database, devices


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m server", description=__doc__, allow_abbrev=False
    )
    from server.shared import __version__

    parser.add_argument(
        "--version", action="version", version="%(prog)s " + __version__
    )
    groups = parser.add_subparsers(required=True)
    for group, desc, actions, execute in [
        (
            "devices",
            "设备管理",
            ("rotate", "list", "revoke", "release"),
            devices.execute,
        ),
        ("database", "数据库", ("status", "migrate", "rollback"), database.execute),
        ("backup", "本机备份", ("run", "watch", "health"), backup_worker.execute),
    ]:
        commands = groups.add_parser(
            group, help=desc, allow_abbrev=False
        ).add_subparsers(dest="action", required=True)
        for name in actions:
            p = commands.add_parser(name, allow_abbrev=False)
            p.set_defaults(execute=execute, dry_run=False, force=False, poll_seconds=60)
            p.add_argument(
                "--settings",
                type=Path,
                default=os.getenv("RIME_SETTINGS", "/config/settings.json"),
            )
            if group == "devices":
                p.add_argument("user")
                if name in ("revoke", "release"):
                    p.add_argument("device")
            elif group == "database":
                if name != "status":
                    p.add_argument("--dry-run", action="store_true")
            elif name == "run":
                p.add_argument("--force", action="store_true")
            else:
                p.add_argument("--poll-seconds", type=int, default=60)
    args = parser.parse_args(argv)
    try:
        return args.execute(args, parser) or 0
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
    ) as exc:
        print("管理操作失败：" + type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
