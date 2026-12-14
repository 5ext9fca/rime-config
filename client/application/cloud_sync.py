"""Cloud transaction orchestration; transport and merge rules are separate."""
"""HTTPS state exchange with conservative three-way configuration merging."""
import base64
import binascii
from client.storage.file_lock import lock_exclusive
import hashlib
import http.client
import json
import math
import os
import subprocess
from pathlib import Path
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from client.storage.snapshots import checked, snapshots
from client.core.dictionary_format import component, validate_snapshot
from client.application.dictionaries import exchange
from client.storage.filesystem import atomic_write
from client.storage.config_paths import safe_path


from client.transport.remote_errors import RemoteError, RevisionChanged
from client.transport.http_transport import request, load_remote
from client.core.manifest import PHRASE, phrase_files
from client.core.merge import merge_file, MergeConflict
from client.transport.wire import encode, decode


def check_revision(remote, baseline, pending):
    floor = max(baseline.get('revision', 0), pending.get('base_revision', 0))
    if type(remote['revision']) is not int or remote['revision'] < floor:
        raise RemoteError('服务端版本回退，请检查数据库恢复记录')


def confirm_snapshot(name, data, current, base, pending, revision):
    """Only remember a GET that matches an independently known snapshot."""
    previous = pending.get('confirmed_dictionaries', {}).get(name, {})
    digest = hashlib.sha256(data).hexdigest()
    candidate = pending.get('dictionaries', {}).get(name)
    value = encode(data)
    if current is None and candidate is not None and candidate != value:
        raise RemoteError(f'词典 {name} 本地快照缺失，待上传内容与远端不同，请核对备份后恢复')
    if (current is not None and current != data and value not in (base, candidate)
            and not (previous.get('sha256') == digest and 0 <= previous['revision'] <= revision)):
        raise RemoteError(f'词典 {name} 快照分叉，远端内容未知，保留双方；请核对设备 ID 和原生同步前备份')
    return {'sha256': digest, 'revision': revision}


def synchronize(config, scope, target, sync_dir, device, state,
                dry_run=False, transport=request, now=None, force=False, resolve=None, native=None, rotate=None):
    if not config['enabled']:
        return 'disabled'
    component(device)
    target, sync_dir, state = [Path(os.path.abspath(Path(p).expanduser())) for p in (target, sync_dir, state)]
    if sync_dir == target or sync_dir in target.parents or target / PHRASE in (sync_dir, *sync_dir.parents):
        raise ValueError("原生快照目录与 Rime 目录或短语冲突")
    for a, b in ((target, state), (state, sync_dir)):
        if a == b or a in b.parents or b in a.parents:
            raise ValueError('远端同步源、状态与 Rime 同步目录不能重叠')
    safe_path(target)
    checked(sync_dir, directory=True)
    safe_path(state)
    files = phrase_files(scope)
    names = scope['dictionaries']['names'] if scope['dictionaries']['enabled'] else []
    if not files and not names:
        return 'disabled'

    def read_phrase():
        from client.config.identity import installation_id
        safe_path(target)
        marker = target / "installation.yaml"
        from client.storage.filesystem import is_link
        if is_link(marker) or not marker.is_file() or installation_id(target) != device:
            raise RemoteError("实际 Rime 目录的安装身份不一致，暂停同步")
        path = safe_path(target, PHRASE)
        try:
            return encode(path.read_bytes())
        except FileNotFoundError:
            if installation_id(target) != device:
                raise RemoteError("实际 Rime 目录已失效")
            return None

    def recheck():
        if files and read_phrase() != local[PHRASE]:
            raise RemoteError("同步期间实际短语已变化，保留本地修改并在下一轮重新合并")

    if dry_run:
        print(f'远端同步计划: {len(files)} 个配置文件，{len(names)} 个词典；不联网或执行原生命令。', flush=True)
        return 'planned'
    now = time.time() if now is None else now
    key = hashlib.sha256(json.dumps([{k:v for k,v in config.items() if k!='token'}, scope, device, str(target), str(sync_dir)], sort_keys=True).encode()).hexdigest()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with safe_path(state, 'lock').open('a') as lock:
        lock_exclusive(lock)
        schedule_path = safe_path(state, 'schedule.json')
        schedule = json.loads(schedule_path.read_text(encoding='utf-8')) if schedule_path.exists() else {}
        if not force and not resolve and schedule.get('key') == key and now < schedule.get('next_attempt', 0):
            return 'blocked' if schedule.get('error') else 'not-due'
        baseline_path = safe_path(state, 'baseline.json')
        baseline = json.loads(baseline_path.read_text(encoding='utf-8')) if baseline_path.exists() else {}
        pending_path = safe_path(state, 'pending.json')
        pending = json.loads(pending_path.read_text(encoding='utf-8')) if pending_path.exists() else {}
        if set(pending.get('configuration', {})) - {PHRASE}:
            raise RemoteError('待确认提交超出授权范围，已停止同步')
        if pending and set(pending) != {'configuration','dictionaries','confirmed_dictionaries','binding','user','base_revision'}:
            raise RemoteError("未知的待确认提交格式，请核对备份")
        if set(baseline.get('configuration',{})) - {PHRASE}:
            raise RemoteError("本地基线超出授权范围")
        binding = [config['url'], device, str(target), str(sync_dir)]
        if pending and pending.get('binding') != binding:
            raise RemoteError('未完成提交属于其他服务或设备，请使用独立状态目录')
        if baseline and baseline.get('binding') != binding:
            raise RemoteError('远端同步状态属于其他服务、设备或目录，请使用独立状态目录')
        try:
            if files:
                read_phrase()
            if rotate:
                rotate()
            remote = transport(config, 'GET')
            if remote['device'] != device:
                raise RemoteError('服务端令牌绑定的 device 与 --device-id 不一致')
            if pending and pending.get('user') != remote['user']:
                raise RemoteError('未完成提交属于其他用户，请使用独立状态目录')
            if baseline and remote['user'] != baseline['user']:
                raise RemoteError('服务端用户已变化，请使用独立状态目录')
            check_revision(remote, baseline, pending)
            allowed = remote['scope']
            if (names and config.get('auto_expand_dictionaries') and allowed['dictionaries']['enabled']
                    and not set(names) <= set(allowed['dictionaries']['names'])):
                expansion=dict(config,url=config['url'].removesuffix('/state')+'/scope/dictionaries')
                transport(expansion,'POST',{'names':names})
                remote=transport(config,'GET')
                if remote['device']!=device or any(x and remote['user'] != x['user'] for x in (baseline, pending)):
                    raise RemoteError('Identity changed during scope expansion')
                check_revision(remote, baseline, pending)
                allowed=remote['scope']
            if set(allowed["configuration"]["files"]) - {PHRASE} or set(remote["configuration"]) - {PHRASE}:
                raise RemoteError("服务端配置超出授权范围")
            if files and (not allowed['configuration']['enabled'] or not set(files) <= set(allowed['configuration']['files'])):
                raise RemoteError('服务端未授权自定义短语')
            if names and (not allowed['dictionaries']['enabled'] or not set(names) <= set(allowed['dictionaries']['names'])):
                missing = sorted(set(names) - set(allowed['dictionaries']['names']))
                raise RemoteError('客户端词典范围超出服务端清单，请启用并对齐服务端范围: ' + ', '.join(missing))
            local, merged, updates, conflicts = {}, {}, {}, {}
            base = {k: v for k, v in baseline.get('configuration', {}).items() if k == PHRASE}
            for name in files:
                local[name] = read_phrase()
                server_value = remote['configuration'].get(name)
                if server_value is not None:
                    decode(server_value)
                if name in base and base[name] is not None and name not in remote['configuration']:
                    raise RemoteError('服务端缺少已同步文件且没有删除标记，拒绝推断删除')
                try:
                    if name not in base and name in remote['configuration'] and server_value is None and local[name] is not None:
                        raise RemoteError('远端删除标记与本地文件冲突')
                    pending_configs = pending.get('configuration', {})
                    known_upload = name in pending_configs and pending_configs[name] == server_value
                    merge_base = server_value if known_upload else base.get(name)
                    merged[name] = merge_file(merge_base, local[name], server_value, name in base or known_upload)
                except (RemoteError, MergeConflict):
                    conflicts[name] = {'base': base.get(name), 'local': local[name], 'remote': server_value}
                    if resolve in ('local', 'remote'):
                        merged[name] = local[name] if resolve == 'local' else server_value
                    else:
                        continue
                if merged[name] != server_value:
                    updates[name] = merged[name]
            if conflicts:
                conflict_path = safe_path(state, 'conflicts.json')
                atomic_write(conflict_path, json.dumps({'revision': remote['revision'], 'files': conflicts}, indent=2).encode())
                if resolve not in ('local', 'remote'):
                    raise RemoteError(f'短语冲突，双方 Base64 内容已保留: {conflict_path}；检查后使用 rime-sync sync --resolve local 或 remote')
                print(f'按显式选择解决 {len(conflicts)} 个短语冲突: {resolve}', flush=True)
            # All config conflicts are detected before native commands or uploads.
            with tempfile.TemporaryDirectory(prefix='incoming-', dir=state) as temp:
                store = Path(temp)
                own_before = snapshots(sync_dir, [device], names) if names else {}
                own_base = baseline.get('dictionaries', {})
                remote_own = remote['dictionaries'].get(device, {})
                confirmed = dict(pending.get('confirmed_dictionaries', {}))
                candidates = dict(pending.get('dictionaries', {}))
                for owner, dictionaries in remote['dictionaries'].items():
                    component(owner)
                    for name, value in dictionaries.items():
                        if name not in names:
                            continue
                        data = decode(value)
                        validate_snapshot(data, owner, name)
                        if owner == device:
                            path_key = f'{device}/{name}.userdb.txt'
                            current = own_before.get(path_key)
                            proof = confirm_snapshot(name, data, current, own_base.get(name), pending, remote['revision'])
                            if value != own_base.get(name):
                                confirmed[name] = proof
                            else:
                                confirmed.pop(name, None)
                            if current is None:
                                # Restore a lost local snapshot without touching a live database.
                                atomic_write(checked(sync_dir / path_key), data)
                        else:
                            atomic_write(store / owner / (name + '.userdb.txt'), data)
                # Native export may replace the only local copy of a confirmed
                # intermediate version. Keep its proof across subsequent PATCHes.
                journal = {'binding': binding, 'user': remote['user'], 'base_revision': remote['revision'],
                           'configuration': pending.get('configuration', {}), 'dictionaries': candidates,
                           'confirmed_dictionaries': confirmed}
                if confirmed and journal != pending:
                    atomic_write(pending_path, json.dumps(journal, indent=2).encode())
                if names:
                    outcome, outgoing = exchange(sync_dir, store, device, state / 'dictionary-apply',
                        names=names, native=native, native_state=state.parent / 'native-all', return_outcome=True)
                else:
                    outgoing = {}
                dictionary_updates = {Path(path).name.removesuffix('.userdb.txt'): encode(data) for path, data in outgoing.items()}
                dictionary_updates = {name: value for name, value in dictionary_updates.items() if remote_own.get(name) != value}
                payload = {'base_revision': remote['revision'], 'configuration': updates, 'dictionaries': dictionary_updates}
                if updates or dictionary_updates:
                    recheck()
                    candidates.update(dictionary_updates)
                    journal['configuration'] = updates
                    atomic_write(pending_path, json.dumps(journal, indent=2).encode())
                    acknowledged = transport(config, 'PATCH', payload)
                    confirmed_files = acknowledged['configuration']
                    if not isinstance(confirmed_files, dict) or any(
                        key not in confirmed_files or confirmed_files[key] != value
                        for key, value in updates.items()
                    ):
                        raise RemoteError('服务端未确认短语提交，保留待确认状态')
                    check_revision(acknowledged, baseline, journal)
                    if (acknowledged['user'] != remote['user'] or acknowledged['device'] != device
                            or any(acknowledged['dictionaries'].get(device, {}).get(k) != v
                                   for k, v in dictionary_updates.items())):
                        raise RemoteError('服务端未确认本设备词典提交，保留待确认状态')
                else:
                    acknowledged = remote
            recheck()
            session = state / 'backups' / uuid.uuid4().hex
            changes = [name for name in files if merged[name] != local[name]]
            for name in changes:
                if local[name] is not None:
                    atomic_write(safe_path(session, name), decode(local[name]))
            completed = []
            try:
                for name in changes:
                    path = safe_path(target, name)
                    recheck()
                    if merged[name] is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, decode(merged[name]))
                    completed.append(name)
                new_base = dict(base)
                new_base.update(merged)
                new_own = dict(own_base)
                new_own.update({Path(path).name.removesuffix('.userdb.txt'): encode(data) for path, data in outgoing.items()})
                mode = 'native-all' if native and names else 'snapshots-only'
                application = outcome.application if names else {'mode': mode, 'names': names}
                atomic_write(baseline_path, json.dumps({'binding': binding, 'user': remote['user'], 'revision': acknowledged['revision'], 'phrase_sync': ('updated' if changes else 'uploaded' if updates else 'unchanged' if files else 'disabled'),
                    'snapshot_transfer': 'success' if names else 'disabled', 'configuration': new_base, 'dictionaries': new_own, 'dictionary_application': application}, indent=2).encode())
            except BaseException:
                for name in reversed(completed):
                    path = safe_path(target, name)
                    if read_phrase() != merged[name]:
                        continue
                    if local[name] is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, decode(local[name]))
                raise
            for snapshot_path in outgoing:
                name = Path(snapshot_path).name.removesuffix('.userdb.txt')
                candidates.pop(name, None)
                confirmed.pop(name, None)
            if candidates or confirmed:
                journal['configuration'] = {}
                atomic_write(pending_path, json.dumps(journal, indent=2).encode())
            else:
                pending_path.unlink(missing_ok=True)
            schedule = {'key': key, 'next_attempt': now + config['interval_seconds']}
            atomic_write(schedule_path, json.dumps(schedule).encode())
            from client.maintenance.backup_retention import completed as complete_backup
            complete_backup(session)
            print(f'服务端同步完成，版本 {acknowledged["revision"]}；短语与词典按启用范围处理。', flush=True)
            return 'synced'
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, RemoteError) as exc:
            atomic_write(schedule_path, json.dumps({'key': key, 'next_attempt': now + config['retry_seconds'], 'error': True}).encode())
            if isinstance(exc, RemoteError):
                raise
            raise RemoteError('远端同步失败；本地修改及上次成功基线保留') from exc

