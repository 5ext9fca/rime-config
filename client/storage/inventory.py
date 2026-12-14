"""Full native sync policy shared by Windows and Unix clients.

The manifest is an additive superset of native user databases and snapshots.
Third-party/config backups created by Rime are never part of dictionary scope.
"""

from pathlib import Path

from client.core.dictionary_format import component
from client.storage.filesystem import is_link
from client.storage.snapshots import checked, snapshots


def database_names(target):
    result = set()
    for path in checked(Path(target), directory=True).iterdir():
        if ".userdb" not in path.name:
            continue
        name, suffix = path.name.split(".userdb", 1)
        if suffix not in ("", ".kct", ".txt") or name.startswith("."):
            raise ValueError("发现不支持或未清理的原生词典，请先检查: " + path.name)
        component(name)
        if is_link(path):
            raise ValueError("原生数据库不能是重解析路径")
        if path.is_dir():
            for child in path.rglob("*"):
                if is_link(child):
                    raise ValueError("原生数据库内部不能含重解析路径")
        else:
            checked(path)
        result.add(name)
    return result


def native_names(target, sync_dir):
    names = database_names(target)
    root = checked(Path(sync_dir), directory=True)
    if root.exists():
        for folder in root.iterdir():
            if is_link(folder):
                raise ValueError("原生同步目录不能含重解析路径")
            if folder.is_dir():
                component(folder.name)
                for key in snapshots(root, [folder.name]):
                    names.add(Path(key).name.removesuffix(".userdb.txt"))
    return names
