"""Back up and apply only the project-owned custom phrase file."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import time
import uuid

from client.storage.file_lock import lock_exclusive
from client.storage.filesystem import atomic_write
from client.storage.config_paths import safe_path
from client.project import SOURCE
from client.core.scope import PHRASE


def default_target(system=None, release=None):
    from client.config.paths import discover, load_paths, platform_key
    return discover(load_paths(SOURCE.parent / 'paths.json'), platform_key(system, release))


def snapshot(source, includes=None, allow_empty=False):
    if includes is not None and list(includes) != [PHRASE]:
        raise ValueError('仅可应用 custom_phrase.txt')
    path = safe_path(source, PHRASE)
    if path.exists():
        return {PHRASE: path.read_bytes()}
    return {}


def observe_configuration(source, target, state, includes=None, allow_empty=False):
    """Read-only observations for the shared planner; no plan replay API."""
    from client.core.plans import configuration
    from client.config.paths import platform_key
    source, target, state = (Path(os.path.abspath(p)) for p in (source, target, state))
    roots = (source, target, state)
    for i, a in enumerate(roots):
        for b in roots[i + 1:]:
            if a == b or a in b.parents or b in a.parents:
                raise ValueError('源目录、目标目录和状态目录不能重叠')
    safe_path(target)
    safe_path(state)
    files = snapshot(source, includes, allow_empty)
    manifest_path = safe_path(state, 'manifest.json')
    old = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else {}
    if old and (old.get('target') != str(target) or old.get('source') != str(source)):
        raise ValueError('状态目录属于不同源或目标，请另选 --state-dir')
    managed = old.get('files', [])
    if not isinstance(managed, list) or not all(isinstance(n, str) for n in managed):
        raise ValueError('状态清单无效')
    managed = [name for name in managed if name == PHRASE]
    if not files and not allow_empty:
        managed = []
    destinations = {}
    for name in sorted(set(files) | set(managed)):
        dest = safe_path(target, name)
        destinations[name] = dest.read_bytes() if dest.exists() else None
    return files, old, configuration(platform_key(), files, destinations, managed)


def recheck_configuration(plan, source, target):
    from client.core.plans import validate, digest
    validate(plan, 'configuration-plan')
    for item in plan['steps']:
        for root, field in ((source, 'after'), (target, 'before')):
            path = safe_path(root, item['id'])
            if digest(path.read_bytes() if path.exists() else None) != item['details'][field]:
                raise ValueError('配置计划已过期，保留并发修改并在下一轮重建计划')


def apply(source, target, state, dry_run=False, includes=None, allow_empty=False):
    source, target, state = (Path(os.path.abspath(p)) for p in (source, target, state))
    roots = (source, target, state)
    for i, a in enumerate(roots):
        for b in roots[i + 1:]:
            if a == b or a in b.parents or b in a.parents:
                raise ValueError('源目录、目标目录和状态目录不能重叠')
    safe_path(target)
    safe_path(state)
    if not dry_run:
        state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with contextlib.ExitStack() as stack:
        # Dry-run is strictly read-only. Actual writers serialize per target.
        if not dry_run:
            lock_path = safe_path(state, 'lock')
            lock = stack.enter_context(lock_path.open('a'))
            lock_exclusive(lock)
        files, old, plan = observe_configuration(source, target, state, includes, allow_empty)
        manifest_path = safe_path(state, 'manifest.json')
        operations = [(item['action'], item['id']) for item in plan['steps'] if item['action'] != 'skip']
        for action, name in operations:
            print(f'{action}\t{name}', flush=True)
        if dry_run:
            return operations
        if not operations and old and old.get('files') == sorted(files):
            return operations
        recheck_configuration(plan, source, target)
        session = state / 'backups' / (time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
        safe_path(session)
        session.mkdir(parents=True)
        # Back up every changed destination before starting any target writes.
        journal = {'source': str(source), 'target': str(target), 'operations': operations,
                   'status': 'prepared', 'plan': plan}
        for action, name in operations:
            dest = safe_path(target, name)
            if dest.exists():
                backup = session / 'files' / name
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
        atomic_write(session / 'journal.json', json.dumps(journal, ensure_ascii=False, indent=2).encode())
        recheck_configuration(plan, source, target)
        completed = []
        try:
            for action, name in operations:
                dest = safe_path(target, name)
                if action == 'delete':
                    dest.unlink()
                else:
                    atomic_write(dest, files[name])
                completed.append((action, name))
            manifest = {'source': str(source), 'target': str(target), 'files': sorted(files)}
            atomic_write(manifest_path, json.dumps(manifest, ensure_ascii=False, indent=2).encode())
        except BaseException:
            for action, name in reversed(completed):
                dest = safe_path(target, name)
                if action == 'create':
                    dest.unlink(missing_ok=True)
                else:
                    atomic_write(dest, (session / 'files' / name).read_bytes())
            raise
        journal['status'] = 'applied'
        atomic_write(session / 'journal.json', json.dumps(journal, ensure_ascii=False, indent=2).encode())
        from client.maintenance.backup_retention import completed as complete_backup
        complete_backup(session)
        print(f'备份与操作记录: {session}', flush=True)
        return operations


