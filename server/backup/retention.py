from server.backup.manifest import backup_entry


def prune(root, manifest, policy, now):
    entries = []
    for p in root.glob("auto-*.manifest.json"):
        entry = backup_entry(p)
        if entry is not None:
            entries.append((entry[0], p, entry[1]))
    entries.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    removed = 0
    for stamp, p, files in entries[policy["keep_minimum"] :]:
        if stamp >= now - policy["retention_days"] * 86400 or p == manifest:
            continue
        for file in files:
            file.unlink()
        p.unlink()
        removed += 1
    return removed
