"""Packaged public defaults and per-user writable paths."""

from pathlib import Path
from importlib.resources import files
from client.storage.config_paths import safe_path
from client.storage.filesystem import atomic_write

DEFAULTS = Path(str(files("client"))) / "defaults"
if not DEFAULTS.is_dir():
    DEFAULTS = DEFAULTS.parent.parent

POLICIES = {
    "paths_config": "paths.json",
    "automation_config": "automation.json",
    "native_sync_config": "native-sync.json",
    "sync_config": "sync-manifest.json",
    "third_party_config": "third-party.json",
    "remote_config": "remote.json",
}


def template(name):
    return DEFAULTS / (name + ".example" if name == "remote.json" else name)


def configure(args, create=False):
    root = args.config_dir
    safe_path(root)
    if create:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for key, name in POLICIES.items():
        if getattr(args, key, None) is not None:
            continue
        dest = safe_path(root, name)
        if not dest.exists() and create:
            atomic_write(dest, template(name).read_bytes())
        setattr(
            args,
            key,
            dest if dest.exists() or args.command == "service" else template(name),
        )
