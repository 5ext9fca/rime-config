import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import client.providers.third_party as t


def blob(data):
    return {'type': 'blob', 'mode': '100644', 'size': len(data),
            'sha': hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()}


class RefreshTests(unittest.TestCase):
    def test_reject_obsolete_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"third.json"
            data=json.loads((Path(__file__).resolve().parents[1]/"third-party.json").read_text())
            del data["version"],data["model"]
            p.write_text(json.dumps(data))
            with self.assertRaises(ValueError): t.load_config(p,[])

    def test_project_config_is_valid_and_includes_entrypoints(self):
        root = Path(__file__).resolve().parents[1]
        scope = json.loads((root / 'sync-manifest.json').read_text())['configuration']['files']
        config = t.load_config(root / 'third-party.json', scope)
        self.assertEqual(config['source']['repository'], 'iDvel/rime-ice')
        self.assertIn('rime_ice.dict.yaml', config['source']['files'])
        self.assertIn('melt_eng.dict.yaml', config['source']['files'])


if __name__ == '__main__':
    unittest.main()
