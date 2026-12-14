import hashlib

_cache = {}


def sha(path, fresh=False):
    if not path.exists():
        return None
    stat = path.stat()
    key = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if not fresh and _cache.get(path, (None,))[0] == key:
        return _cache[path][1]
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1048576), b""):
            h.update(chunk)
    _cache[path] = (key, h.hexdigest())
    return h.hexdigest()
