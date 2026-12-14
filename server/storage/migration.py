"""Compatibility entry point. New code uses server.management.migration."""

from server.storage.conversion import convert


def run(path, settings_path, target=None, dry_run=False):
    from server.management.migration import run as migrate

    return migrate(path, settings_path, target, dry_run, converter=convert)
