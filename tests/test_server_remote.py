import base64
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT))
from server.app import create_app
import client.application.cloud_sync as remote
import client.transport.http_transport as http_transport
from test_dictionary_bootstrap import NATIVE_MANAGER


def encoded(text):
    return base64.b64encode(text.encode()).decode()


def snapshot(device):
    return f'# Rime user dictionary\n#@/db_type\tuserdb\n#@/db_name\trime_ice\n#@/user_id\t{device}\nce shi \t测试\tc=1 d=1 t=1\n'.encode()


class ServerFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.scope = {'version': 1, 'configuration': {'enabled': True, 'files': ['custom_phrase.txt']},
                      'dictionaries': {'enabled': True, 'names': ['rime_ice']}}
        (self.root / 'scope.json').write_text(json.dumps(self.scope))
        self.settings = {'database': 'state.sqlite3', 'scope': 'scope.json', 'max_request_bytes': 1024 * 1024,
                         'max_state_bytes': 2 * 1024 * 1024,
                         'devices': [{'user': 'hx', 'device': 'a', 'token': 'a' * 40},
                                     {'user': 'hx', 'device': 'b', 'token': 'b' * 40},
                                     {'user': 'other', 'device': 'c', 'token': 'c' * 40}]}
        devices=self.settings.pop('devices')
        self.settings.update(auto_expand_dictionaries=False,max_dictionaries=128,backups=dict(enabled=True,interval_seconds=86400,retention_days=30,keep_minimum=7))
        self.settings['users']=['hx','other']
        self.settings_path = self.root / 'settings.json'
        self.settings_path.write_text(json.dumps(self.settings))
        self.app = create_app(self.settings_path)
        import sqlite3
        from server import credentials
        with sqlite3.connect(self.root/'state.sqlite3') as db:
            for d in devices:
                credentials.register(db,d['user'],dict(device=d['device'],token=d['token']))

    def call(self, method='GET', body=None, device='a', route='/rime/v1/state', headers=None):
        raw = json.dumps(body).encode() if body is not None else b''
        env = {'REQUEST_METHOD': method, 'PATH_INFO': route, 'HTTP_AUTHORIZATION': 'Bearer ' + device * 40,
               'CONTENT_TYPE': 'application/json', 'CONTENT_LENGTH': str(len(raw)), 'wsgi.input': io.BytesIO(raw)}
        from client.version import __version__
        env['HTTP_X_RIME_SYNC_VERSION']=__version__
        env.update(headers or {})
        status = []
        response = b''.join(self.app(env, lambda s, h: status.append((int(s.split()[0]), dict(h)))))
        self.assertEqual(status[0][1]['Cache-Control'], 'private, no-store')
        return status[0][0], json.loads(response)

    def upload(self, revision=0, config=None, dictionaries=None, device='a'):
        return self.call('PATCH', {'base_revision': revision, 'configuration': config or {}, 'dictionaries': dictionaries or {}}, device)

    def transport(self, device):
        def send(config, method, payload=None):
            status, body = self.call(method, payload, device)
            if status == 409:
                raise remote.RevisionChanged('revision conflict')
            if status != 200:
                raise remote.RemoteError(f'HTTP {status}')
            return body
        return send


class ServerTests(ServerFixture):
    def test_auth_health_isolation_persistence_and_idempotence(self):
        self.assertEqual(self.call(headers={'HTTP_AUTHORIZATION': 'Bearer invalid'})[0], 401)
        self.assertEqual(self.call(route='/healthz')[0], 200)
        self.assertEqual(self.upload(config={'custom_phrase.txt': encoded('initial')})[1]['revision'], 1)
        self.assertEqual(self.upload(1, {'custom_phrase.txt': encoded('initial')})[1]['revision'], 1)
        self.assertEqual(self.call(device='b')[1]['configuration']['custom_phrase.txt'], encoded('initial'))
        self.assertEqual(self.call(device='c')[1]['configuration'], {})
        self.app = create_app(self.settings_path)
        self.assertEqual(self.call()[1]['revision'], 1)

    def test_version_gate(self):
        from client.version import __version__
        for route in ("state","devices/register","token/refresh","scope/dictionaries","version"):
            for version in (None,"1.1.0","1.02.0","2.0.0","1.2","1.2.0,1.2.0"):
                status, body=self.call("POST",{},route="/rime/v1/"+route,headers={"HTTP_X_RIME_SYNC_VERSION":version})
                self.assertEqual((status,body["error"]),(400,"unsupported_version"))
        for version in ("1.2.0","1.99.0",__version__):
            self.assertEqual(self.call(headers={"HTTP_X_RIME_SYNC_VERSION":version})[0],200)

    def test_stale_version_does_not_overwrite(self):
        self.upload(config={'custom_phrase.txt': encoded('first')})
        self.assertEqual(self.upload(config={'custom_phrase.txt': encoded('stale')})[0], 409)
        self.assertEqual(self.call()[1]['configuration']['custom_phrase.txt'], encoded('first'))

    def test_scope_and_snapshot_ownership(self):
        for name in ('../outside', 'cn_dicts/base.dict.yaml', 'user.yaml'):
            self.assertEqual(self.upload(config={name: encoded('bad')})[0], 403)
        self.assertEqual(self.upload(dictionaries={'rime_ice': remote.encode(snapshot('b'))})[0], 400)
        self.assertEqual(self.upload(dictionaries={'rime_ice': remote.encode(snapshot('a'))})[0], 200)
        self.assertIn('a', self.call()[1]['dictionaries'])
        self.scope['dictionaries']['enabled'] = False
        (self.root / 'scope.json').write_text(json.dumps(self.scope))
        self.assertEqual(self.call()[1]['dictionaries']['a'], {})
        self.assertEqual(self.upload(1, dictionaries={'rime_ice': remote.encode(snapshot('a'))})[0], 403)

    def test_protocol_errors_and_limits(self):
        self.assertEqual(self.call('DELETE')[0], 405)
        self.assertEqual(self.call(route='/elsewhere')[0], 404)
        self.assertEqual(self.call('PATCH', {}, headers={'CONTENT_TYPE': 'text/plain'})[0], 415)
        self.assertEqual(self.call('PATCH', {}, headers={'CONTENT_LENGTH': ''})[0], 411)
        self.assertEqual(self.call('PATCH', {}, headers={'CONTENT_LENGTH': '999999999'})[0], 413)
        self.assertEqual(self.upload(config={'custom_phrase.txt': 'not base64'})[0], 400)
        self.settings['max_state_bytes'] = 10
        self.settings_path.write_text(json.dumps(self.settings))
        self.app = create_app(self.settings_path)
        self.assertEqual(self.upload(config={'custom_phrase.txt': encoded('too large')})[0], 413)
        self.assertEqual(self.call()[1]['revision'], 0)


class RemoteTests(ServerFixture):
    def setUp(self):
        super().setUp()
        self.config = {'enabled': True, 'url': 'https://example.test/rime/v1/state', 'token_refresh_seconds':0,'auto_expand_dictionaries':False,
                       'interval_seconds': 60, 'retry_seconds': 10, 'timeout_seconds': 5}
        for device in ('a', 'b'):
            source = self.root / device / 'rime'
            source.mkdir(parents=True)
            (source / "installation.yaml").write_text("installation_id: " + device)
            (source / 'custom_phrase.txt').write_text('initial-a')
            (source / 'b.custom.yaml').write_text('initial-b')

    def run_sync(self, device='a', **kw):
        root = self.root / device
        return remote.synchronize(self.config, self.scope, root / 'rime', root / 'rime/sync', device,
                                  root / 'state', transport=kw.pop('transport', self.transport(device)), force=True, **kw)

    def test_snapshot_only_retry_preserves_native_quarantine(self):
        from client.application.dictionaries import exchange
        from client.native.manager import FullNativeSync
        from client.platforms.platform_execution import get_executor
        root = self.root / 'a'
        target = root / 'rime'
        sync = target / 'sync'
        native = FullNativeSync(target, sync, 'a', self.root / 'scope.json',
                                root / 'native-all', executor=get_executor(), command=json.dumps([sys.executable]))
        def interrupt(*args):
            (sync / 'a').mkdir(parents=True)
            (sync / 'a/rime_ice.userdb.txt').write_bytes(snapshot('a'))
            raise ValueError('interrupted')
        with patch.object(native, 'execute', side_effect=interrupt), self.assertRaises(remote.RemoteError):
            self.run_sync(native=native)
        self.run_sync()
        server = self.call()[1]
        self.assertNotIn('a', server['dictionaries'])
        self.assertIn('custom_phrase.txt', server['configuration'])
        self.assertEqual(exchange(sync, root / 'store', 'a', root / 'dictionaries',
                                  names=['rime_ice']), (0, 0))
        self.assertFalse((root / 'store/a/rime_ice.userdb.txt').exists())

    def test_missing_patch_confirmation_preserves_pending(self):
        def ignored(config, method, payload=None):
            return self.call()[1]
        state = self.root / 'a/state'
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=ignored)
        self.assertFalse((state / 'baseline.json').exists())
        self.assertTrue((state / 'pending.json').exists())
        self.run_sync()
        previous = (state / 'baseline.json').read_bytes()
        (self.root / 'a/rime/custom_phrase.txt').unlink()
        def missing_null(config, method, payload=None):
            result = self.transport('a')(config, method, payload)
            if method == 'PATCH':
                result['configuration'].clear()
            return result
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=missing_null)
        self.assertEqual((state / 'baseline.json').read_bytes(), previous)
        self.run_sync()
        self.assertFalse((state / 'pending.json').exists())

    def test_legacy_server_cannot_write_external_files(self):
        self.scope['configuration']['files'].append('b.custom.yaml')
        send = self.transport('a')
        def legacy(config, method, payload=None):
            if method == 'PATCH':
                self.assertEqual(set(payload['configuration']), {'custom_phrase.txt'})
            response = send(config, method, payload)
            response['scope']['configuration']['files'].append('b.custom.yaml')
            response['configuration']['b.custom.yaml'] = encoded('remote')
            return response
        with self.assertRaises(remote.RemoteError):self.run_sync(transport=legacy)
        self.assertEqual((self.root / 'a/rime/b.custom.yaml').read_text(), 'initial-b')
        self.assertFalse((self.root/'a/state/baseline.json').exists())

    def test_unresolved_legacy_upload_blocks_migration(self):
        self.run_sync()
        path = self.root / 'a/state/pending.json'
        base = json.loads(path.with_name('baseline.json').read_bytes())
        path.write_text(json.dumps(dict(base, configuration={'old.yaml': encoded('unsent')})))
        before = path.read_bytes()
        with self.assertRaisesRegex(remote.RemoteError, '待确认提交'):
            self.run_sync()
        self.assertEqual(path.read_bytes(), before)

    def test_two_clients_merge_apply_and_tombstone(self):
        self.run_sync('a')
        self.run_sync('b')
        (self.root / 'a/rime/custom_phrase.txt').write_text('edit-a')
        self.run_sync('a')
        (self.root / 'b/rime/b.custom.yaml').write_text('edit-b')
        self.run_sync('b')
        self.run_sync('a')
        for device in ('a', 'b'):
            self.assertEqual((self.root / device / 'rime/custom_phrase.txt').read_text(), 'edit-a')
            self.assertEqual((self.root / device / 'rime/b.custom.yaml').read_text(), 'edit-b' if device=='b' else 'initial-b')
        (self.root / 'a/rime/custom_phrase.txt').unlink()
        self.run_sync('a')
        self.run_sync('b')
        self.assertFalse((self.root / 'b/rime/custom_phrase.txt').exists())
        self.assertFalse((self.root / 'b/rime/custom_phrase.txt').exists())
        self.assertIsNone(self.call()[1]['configuration']['custom_phrase.txt'])

    def test_full_native_failure_blocks_upload_and_scope_checked_first(self):
        from unittest.mock import Mock
        native = Mock()
        native.run.side_effect = ValueError('native sync failed')
        with self.assertRaises(remote.RemoteError):
            self.run_sync(native=native)
        native.run.assert_called_once_with(['rime_ice'])
        self.assertEqual(self.call()[1]['revision'], 0)
        self.assertFalse((self.root / 'a/state/baseline.json').exists())
        native.reset_mock()
        self.scope['dictionaries']['names'].append('new-dictionary')
        # ServerFixture holds its independently persisted server scope.
        with self.assertRaises(remote.RemoteError):
            self.run_sync(native=native)
        native.run.assert_not_called()
        self.assertEqual(self.call()[1]['revision'], 0)

    def test_deferred_native_keeps_cloud_config_and_received_snapshots(self):
        from unittest.mock import Mock
        self.upload(device='b', dictionaries={'rime_ice': remote.encode(snapshot('b'))})
        own=self.root/'a/rime/sync/a';own.mkdir(parents=True)
        (own/'rime_ice.userdb.txt').write_bytes(snapshot('a'))
        native=Mock(publish_allowed=False, application={'mode':'native-all','status':'deferred','reason':'retry-wait'})
        self.run_sync(native=native)
        server=self.call()[1]
        self.assertEqual(server['configuration']['custom_phrase.txt'],encoded('initial-a'))
        self.assertNotIn('a',server['dictionaries'])
        self.assertEqual((self.root/'a/rime/sync/b/rime_ice.userdb.txt').read_bytes(),snapshot('b'))
        baseline=json.loads((self.root/'a/state/baseline.json').read_text())
        self.assertEqual(baseline['dictionary_application']['status'],'deferred')
        native.publish_allowed=True
        native.application={'mode':'native-all','status':'success'}
        self.run_sync(native=native)
        self.assertEqual(self.call()[1]['dictionaries']['a']['rime_ice'],remote.encode(snapshot('a')))

    def test_conflict_blocks_upload_and_explicit_local_resolution(self):
        self.run_sync('a')
        self.run_sync('b')
        (self.root / 'a/rime/custom_phrase.txt').write_text('A')
        (self.root / 'b/rime/custom_phrase.txt').write_text('B')
        self.run_sync('a')
        with self.assertRaises(remote.RemoteError):
            self.run_sync('b')
        self.assertEqual((self.root / 'b/rime/custom_phrase.txt').read_text(), 'B')
        self.assertTrue((self.root / 'b/state/conflicts.json').exists())
        self.assertEqual(self.call()[1]['configuration']['custom_phrase.txt'], encoded('A'))
        self.run_sync('b', resolve='local')
        self.assertEqual(self.call()[1]['configuration']['custom_phrase.txt'], encoded('B'))

    def test_snapshot_upload_download_and_exclusion(self):
        for device in ('a', 'b'):
            folder = self.root / device / 'rime/sync' / device
            folder.mkdir(parents=True)
            (folder / 'rime_ice.userdb.txt').write_bytes(snapshot(device))
            (folder / 'unselected.userdb.txt').write_text('invalid private ignored')
        self.run_sync('a')
        self.run_sync('b')
        self.run_sync('a')
        self.assertEqual((self.root / 'b/rime/sync/a/rime_ice.userdb.txt').read_bytes(), snapshot('a'))
        self.assertEqual((self.root / 'a/rime/sync/b/rime_ice.userdb.txt').read_bytes(), snapshot('b'))
        self.assertEqual(set(self.call()[1]['dictionaries']['a']), {'rime_ice'})

    def test_offline_and_lost_upload_response_can_retry(self):
        def offline(*args):
            raise remote.RemoteError('offline')
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=offline)
        self.assertFalse((self.root / 'a/state/baseline.json').exists())
        send = self.transport('a')
        def lose_reply(config, method, payload=None):
            result = send(config, method, payload)
            if method == 'PATCH':
                raise remote.RemoteError('lost response')
            return result
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=lose_reply)
        self.assertEqual(self.call()[1]['revision'], 1)
        self.run_sync()
        self.assertEqual(self.call()[1]['revision'], 1)

    def test_scope_disabled_dry_run_and_first_sync_conflict(self):
        with patch.object(remote, 'request') as request:
            self.run_sync(dry_run=True, transport=request)
            request.assert_not_called()
        self.assertFalse((self.root / 'a/state').exists())
        self.run_sync('a')
        (self.root / 'b/rime/custom_phrase.txt').write_text('different initial content')
        with self.assertRaises(remote.RemoteError):
            self.run_sync('b')
        self.scope['configuration']['enabled'] = False
        self.scope['dictionaries']['enabled'] = False
        self.assertEqual(self.run_sync('b'), 'disabled')

    def test_wrong_device_and_stale_cas_keep_baseline(self):
        with self.assertRaises(remote.RemoteError):
            self.run_sync('a', transport=self.transport('b'))
        send = self.transport('a')
        def race(config, method, payload=None):
            if method == 'PATCH':
                self.upload(payload['base_revision'], {'custom_phrase.txt': encoded('racer')}, device='b')
            return send(config, method, payload)
        with self.assertRaises(remote.RevisionChanged):
            self.run_sync('a', transport=race)
        self.assertFalse((self.root / 'a/state/baseline.json').exists())
        self.assertEqual((self.root / 'a/rime/b.custom.yaml').read_text(), 'initial-b')

    def test_lost_response_then_new_local_edits_recover_from_pending(self):
        folder = self.root / 'a/rime/sync/a'
        folder.mkdir(parents=True)
        (folder / 'rime_ice.userdb.txt').write_bytes(snapshot('a'))
        send = self.transport('a')
        def lose_reply(config, method, payload=None):
            result = send(config, method, payload)
            if method == 'PATCH':
                raise remote.RemoteError('lost response')
            return result
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=lose_reply)
        (self.root / 'a/rime/custom_phrase.txt').write_text('new local edit')
        new_snapshot = snapshot('a').replace(b'c=1', b'c=2')
        (folder / 'rime_ice.userdb.txt').write_bytes(new_snapshot)
        self.run_sync()
        latest = self.call()[1]
        self.assertEqual(latest['configuration']['custom_phrase.txt'], encoded('new local edit'))
        self.assertEqual(latest['dictionaries']['a']['rime_ice'], remote.encode(new_snapshot))
        self.assertFalse((self.root / 'a/state/pending.json').exists())

    def test_repeated_retry_preserves_intermediate_snapshot(self):
        path = self.root / 'a/rime/sync/a/rime_ice.userdb.txt'
        path.parent.mkdir(parents=True)
        first = snapshot('a')
        second = first.replace(b'c=1', b'c=2')
        third = first.replace(b'c=1', b'c=3')
        path.write_bytes(first)
        self.run_sync()
        send = self.transport('a')

        def lost(config, method, payload=None):
            result = send(config, method, payload)
            if method == 'PATCH':
                raise remote.RemoteError('lost')
            return result

        path.write_bytes(second)
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=lost)
        journal = self.root / 'a/state/pending.json'
        legacy = json.loads(journal.read_bytes())
        legacy.pop('confirmed_dictionaries')
        original = journal.read_bytes()
        journal.write_text(json.dumps(legacy))
        with self.assertRaises(remote.RemoteError): self.run_sync()
        journal.write_bytes(original)

        def race(config, method, payload=None):
            if method == 'PATCH':
                self.upload(payload['base_revision'], {'custom_phrase.txt': encoded('other')}, device='b')
            return send(config, method, payload)

        path.write_bytes(third)
        with self.assertRaises(remote.RevisionChanged):
            self.run_sync(transport=race)
        self.assertIn('rime_ice', json.loads(journal.read_bytes())['confirmed_dictionaries'])
        self.run_sync()
        self.run_sync()
        state = self.call()[1]
        self.assertEqual(state['revision'], 4)
        self.assertEqual(state['dictionaries']['a']['rime_ice'], remote.encode(third))
        self.assertEqual(state['configuration']['custom_phrase.txt'], encoded('other'))
        self.assertFalse(journal.exists())
        root = self.root / 'a'
        send_again = unittest.mock.Mock()
        result = remote.synchronize(self.config, self.scope, root / 'rime', root / 'rime/sync',
                                    'a', root / 'state', transport=send_again)
        self.assertEqual(result, 'not-due')
        send_again.assert_not_called()

    def test_mixed_scope_and_rollback_during_retry(self):
        folder = self.root / 'a/rime/sync/a'
        folder.mkdir(parents=True)
        self.scope['dictionaries']['names'].append('luna_pinyin')
        (self.root / 'scope.json').write_text(json.dumps(self.scope))
        for name in self.scope['dictionaries']['names']:
            (folder / (name + '.userdb.txt')).write_bytes(snapshot('a').replace(b'rime_ice', name.encode()))
        self.run_sync()
        self.upload(1, {'custom_phrase.txt': encoded('other')}, device='b')
        file = folder / 'rime_ice.userdb.txt'
        file.write_bytes(snapshot('a').replace(b'c=1', b'c=3'))
        send = self.transport('a')

        def offline(config, method, payload=None):
            if method == 'PATCH':
                raise remote.RemoteError('offline')
            return send(config, method, payload)

        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=offline)
        with self.assertRaisesRegex(remote.RemoteError, '版本回退'):
            self.run_sync(transport=lambda *_: dict(self.call()[1], revision=1))
        self.scope['dictionaries']['names'] = ['luna_pinyin']
        self.run_sync()
        journal = self.root / 'a/state/pending.json'
        self.assertEqual(json.loads(journal.read_bytes())['dictionaries']['rime_ice'], remote.encode(file.read_bytes()))
        self.scope['dictionaries']['names'].append('rime_ice')
        self.run_sync()
        self.assertFalse(journal.exists())

    def test_native_interruption_and_unknown_fork(self):
        from unittest.mock import Mock
        path = self.root / 'a/rime/sync/a/rime_ice.userdb.txt'
        path.parent.mkdir(parents=True)
        first = snapshot('a')
        path.write_bytes(first)
        self.upload(dictionaries={'rime_ice': remote.encode(first)})
        native = Mock()

        def interrupt(names):
            path.write_bytes(first.replace(b'c=1', b'c=2'))
            raise OSError('interrupted')

        native.run.side_effect = interrupt
        with self.assertRaises(remote.RemoteError):
            self.run_sync(native=native)
        native.run.side_effect = None
        native.application = {'status': 'deferred'}
        native.publish_allowed = False
        self.run_sync(native=native)
        self.assertTrue((self.root / 'a/state/pending.json').exists())
        revision = self.call()[1]['revision']
        unknown = remote.encode(first.replace(b'c=1', b'c=9'))
        self.upload(revision, dictionaries={'rime_ice': unknown})
        with self.assertRaisesRegex(remote.RemoteError, 'rime_ice.*分叉'):
            self.run_sync(native=native)
        self.assertEqual(native.run.call_count, 2)
        self.assertEqual(self.call()[1]['dictionaries']['a']['rime_ice'], unknown)

    def test_remote_changes_backup_local_and_all_file_deletion_applies(self):
        self.run_sync('a')
        self.run_sync('b')
        (self.root / 'a/rime/custom_phrase.txt').write_text('remote edit')
        self.run_sync('a')
        self.run_sync('b')
        backups = list((self.root / 'b/state/backups').glob('*/custom_phrase.txt'))
        self.assertEqual(backups[0].read_text(), 'initial-a')
        for name in self.scope['configuration']['files']:
            (self.root / 'a/rime' / name).unlink()
        self.run_sync('a')
        self.run_sync('b')
        for name in self.scope['configuration']['files']:
            self.assertFalse((self.root / 'b/rime' / name).exists())

    def test_dry_run_and_transport_enforce_https_and_refuse_redirect(self):
        self.assertIsNone(http_transport.NoRedirect().redirect_request(None, None, 302, '', {}, 'https://other.test'))
        path = self.root / 'remote.json'
        for url in ('http://example.test/rime/v1/state', 'https://token@example.test/rime/v1/state', 'https://example.test/rime/v1/state?token=x'):
            config = dict(self.config, url=url)
            path.write_text(json.dumps(config))
            with self.assertRaises(ValueError):
                http_transport.load_remote(path)

    @unittest.skipUnless(NATIVE_MANAGER,'Requires installed librime tools')
    def test_remote_only_dictionary_first_landing_and_upload(self):
        import subprocess
        native_platform='macos' if sys.platform=='darwin' else 'linux'
        from client.native.manager import FullNativeSync
        from client.platforms.platform_execution import get_executor
        from client.platforms.dictionary_bootstrap import ensure
        self.assertEqual(self.upload(dictionaries={'rime_ice':remote.encode(snapshot('a'))})[0],200)
        root=self.root/'b';target=root/'rime';target.mkdir(exist_ok=True);(target/'installation.yaml').write_text('installation_id: b\n')
        native=FullNativeSync(target,target/'sync','b',self.root/'scope.json',root/'native',executor=get_executor(), builtin=True)
        class RealIsolatedExecutor:
            platform=native_platform
            def observe_idle(self,threshold,delegated=False):
                from client.maintenance.idle import Observation
                return Observation('idle','isolated-test',0)
            def native(self,**context):
                assert context['names']=={'rime_ice'},'Completion scope must include the new remote-only name'
                ensure(context['target'],context['sync_dir'],context['device'],context['names'],context['session'],native_platform)
                subprocess.run([NATIVE_MANAGER,'--sync'],cwd=context['target'],check=True,capture_output=True)
                return {'status':'success','names':sorted(context['names'])}
        native.executor=RealIsolatedExecutor()
        self.run_sync('b',native=native)
        self.assertTrue((target/'rime_ice.userdb').is_dir())
        self.assertEqual(native.application['status'],'success')
        exported=(target/'sync/b/rime_ice.userdb.txt').read_bytes()
        self.assertEqual(remote.decode(self.call(device='b')[1]['dictionaries']['b']['rime_ice']),exported)
        version=self.call(device='b')[1]['revision']
        self.run_sync('b',native=native)
        self.assertEqual(native.application['reason'],'interval')
        self.assertEqual(self.call(device='b')[1]['revision'],version)

    def test_missing_installation_does_not_publish_deletion(self):
        self.run_sync()
        (self.root / "a/rime/custom_phrase.txt").unlink()
        (self.root / "a/rime/installation.yaml").unlink()
        with self.assertRaises(remote.RemoteError):
            self.run_sync()
        self.assertEqual(self.call()[1]["configuration"]["custom_phrase.txt"], encoded("initial-a"))

    def test_edit_during_upload_survives_and_retries(self):
        send = self.transport("a")
        phrase = self.root / "a/rime/custom_phrase.txt"
        def concurrent(config, method, payload=None):
            response = send(config, method, payload)
            if method == "PATCH":
                phrase.write_text("edited")
            return response
        with self.assertRaises(remote.RemoteError):
            self.run_sync(transport=concurrent)
        self.assertEqual(phrase.read_text(), "edited")
        self.run_sync()
        self.assertEqual(self.call()[1]["configuration"]["custom_phrase.txt"], encoded("edited"))

    def test_first_pull_and_standalone_snapshot_directory(self):
        self.run_sync()
        target = self.root / "b/rime"
        phrase = target / "custom_phrase.txt"
        phrase.unlink()
        remote.synchronize(self.config, self.scope, target, self.root / "external", "b",
                           self.root / "b/state", transport=self.transport("b"))
        self.assertEqual(phrase.read_text(), "initial-a")
