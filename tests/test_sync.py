import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import client.core.configuration as sync


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.source, self.target, self.state = (root / p for p in ('source', 'target', 'state'))
        self.source.mkdir()
        self.target.mkdir()
        (self.source / 'custom_phrase.txt').write_text('new')

    def apply(self, **kwargs):
        return sync.apply(self.source, self.target, self.state, **kwargs)

    def test_apply_backup_idempotence_and_drift(self):
        (self.target / 'custom_phrase.txt').write_text('old')
        (self.target / 'user.yaml').write_text('runtime')
        self.apply()
        backup = next(self.state.glob('backups/*/files/custom_phrase.txt'))
        self.assertEqual(backup.read_text(), 'old')
        self.assertEqual(self.apply(), [])
        (self.target / 'custom_phrase.txt').write_text('client edit')
        self.apply()
        self.assertEqual((self.target / 'custom_phrase.txt').read_text(), 'new')
        self.assertEqual((self.target / 'user.yaml').read_text(), 'runtime')
        self.assertEqual((self.source / 'custom_phrase.txt').read_text(), 'new')

    def test_legacy_manifest_never_prunes_external_files(self):
        self.apply()
        path = self.state/'manifest.json'
        old = json.loads(path.read_text())
        old['files'].append('external.yaml')
        path.write_text(json.dumps(old))
        (self.target/'external.yaml').write_text('keep')
        (self.source/'external.yaml').write_text('ignore')
        (self.source/'custom_phrase.txt').unlink()
        self.assertEqual(self.apply(allow_empty=True), [('delete', 'custom_phrase.txt')])
        self.assertEqual((self.target/'external.yaml').read_text(), 'keep')
        with self.assertRaises(ValueError):
            self.apply(includes=['external.yaml'])

    def test_dry_run_and_failure_rollback(self):
        file = self.target/'custom_phrase.txt'
        file.write_text('old')
        self.apply(dry_run=True)
        self.assertFalse(self.state.exists())
        original = sync.atomic_write
        def fail(path, data):
            if path.name == 'manifest.json':
                raise OSError('simulated failure')
            original(path, data)
        with patch.object(sync,'atomic_write',fail), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(file.read_text(), 'old')

    def test_unsafe_source_rejected(self):
        with self.assertRaises(ValueError):
            sync.apply(self.source, self.source, self.state)
        file = self.source/'custom_phrase.txt'
        file.unlink()
        self.assertEqual(self.apply(), [])
        try:
            file.symlink_to(self.target/'elsewhere')
        except OSError as exc:
            if getattr(exc,'winerror',None)==1314:
                self.skipTest('symlink privilege unavailable')
            raise
        with self.assertRaises(ValueError):
            self.apply()
