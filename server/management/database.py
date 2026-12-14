import json
import sqlite3
import sys

from server.settings import load
from server.management.migration import run
from server.storage.schema import SchemaError


def execute(args, parser):
    _, path, _ = load(args.settings)
    target = {"status": None, "migrate": 1, "rollback": 0}[args.action]
    try:
        result = run(path, args.settings, target, args.dry_run)
    except SchemaError:
        print("数据库结构或版本不受支持", file=sys.stderr)
        return 1
    except (
        ValueError,
        TypeError,
        sqlite3.Error,
        OSError,
        RecursionError,
        KeyError,
    ) as exc:
        print(
            "数据库检查或转换失败，请检查空间、锁、数据完整性和 migration-archives 归档目录。"
            + type(exc).__name__,
            file=sys.stderr,
        )
        return 1
    print(json.dumps(result))
