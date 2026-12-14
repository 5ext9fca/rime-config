import io
import json
import unittest
from unittest.mock import patch

from client import version
from client.transport import http_transport as http


class Versions(unittest.TestCase):
    cfg = dict(
        url="https://example.test/rime/v1/state", timeout_seconds=1, token="x" * 40
    )

    def test_release(self):
        self.assertTrue(version.compatible(version.__version__))
        self.assertTrue(version.compatible(f"{version.MAJOR}.99999.1"))
        self.assertFalse(version.compatible(f"{version.MAJOR + 1}.0.0"))
        self.assertEqual(
            version.MINIMUM, (1, 2, 0) if version.MAJOR == 1 else (version.MAJOR, 0, 0)
        )

    @patch("urllib.request.build_opener")
    def test_old_server_cannot_receive_write(self, opener):
        for value in (None, "1.1.0", "2.0.0", "1.2"):
            response = io.BytesIO(b"{}")
            response.headers = {version.HEADER: value}
            opener.return_value.open.return_value = response
            with self.assertRaises(http.VersionError):
                http.request(self.cfg, "PATCH", {})
            sent = opener.return_value.open.call_args.args[0]
            self.assertTrue(sent.full_url.endswith("/version"))
            self.assertFalse(sent.has_header("Authorization"))
            self.assertEqual(
                sent.get_header(version.HEADER.capitalize()), version.__version__
            )
        self.assertEqual(opener.return_value.open.call_count, 4)

    @patch("urllib.request.build_opener")
    def test_missing_version_rejects_response(self, opener):
        response = io.BytesIO(b"{}")
        response.headers = {}
        opener.return_value.open.return_value = response
        with self.assertRaises(http.VersionError):
            http.request(self.cfg, "GET")

    def test_reject_legacy_settings(self):
        cfg = json.loads(http.Path("remote.json.example").read_text())
        with self.assertRaises(ValueError):
            http.validate_remote(dict(cfg, token_env="OLD"))
        del cfg["auto_expand_dictionaries"]
        with self.assertRaises(ValueError):
            http.validate_remote(cfg)
