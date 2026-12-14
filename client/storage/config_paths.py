from client.core.paths import MODEL, relative_name
from client.core.paths import windows_reserved as windows_reserved
from client.storage.filesystem import is_link


def safe_path(root, name='', *, resource=False):
    path = root
    # Check ancestors as well: never traverse a destination symlink.
    for p in reversed((root, *root.parents)):
        if is_link(p):
            raise ValueError(f'拒绝符号链接: {p}')
        if p.exists() and not p.is_dir():
            raise ValueError(f'目录被文件阻挡: {p}')
    if name:
        parts = (MODEL,) if resource and name==MODEL else relative_name(name).parts
        for i, part in enumerate(parts):
            path /= part
            if is_link(path):
                raise ValueError(f'拒绝符号链接: {path}')
            if path.exists() and (not path.is_file() if i == len(parts) - 1 else not path.is_dir()):
                raise ValueError(f'路径类型冲突: {path}')
    return path


