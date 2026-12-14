import contextlib
import io
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import client.config.identity as identity
import client.sync.cloud as remote
from client.sync.registration import initialize
import urllib.request
import client.transport.http_transport as http_transport
import client.cli as cli
import client.application.runtime as runtime


original_request = http_transport.request


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.target = self.root / "rime"
        self.target.mkdir()
        (self.target / "installation.yaml").write_bytes(
            b'installation_id: "test-device"\r\n'
        )
        self.path = self.root / "device.local.json"
        self.remote = self.root / "remote.json"
        mock = patch.object(
            http_transport,
            "request",
            return_value=dict(status="registered", device="test-device", user="test"),
        )
        self.request = mock.start()
        self.addCleanup(mock.stop)
        self.token = "test-token-" + "x" * 40

    def init(self):
        output = io.StringIO()
        with (
            patch.object(sys, "stdin", io.StringIO(self.token + "\n")),
            contextlib.redirect_stdout(output),
        ):
            result = initialize(
                self.path,
                self.target,
                token_stdin=True,
                remote_path=self.remote,
                server_url="https://example.test",
            )
        self.assertNotIn(self.token, output.getvalue())
        return result

    def test_auto_detect_save_permissions_and_reinit(self):
        value = self.init()
        self.assertEqual(value["installation_id"], "test-device")
        self.assertEqual(identity.load_identity(self.path), value)
        if __import__("os").name != "nt":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.request.return_value = dict(
            device="test-device", user="test", revision=0, configuration={}, dictionaries={},
            scope={"version": 1, "configuration": {"enabled": True, "files": ["custom_phrase.txt"]},
                   "dictionaries": {"enabled": False, "names": []}},
        )
        with (
            patch.object(sys, "stdin", io.StringIO()),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            initialize(self.path, self.target, remote_path=self.remote)
        self.assertEqual(identity.load_identity(self.path), value)

    def test_wrong_id_and_invalid_token_do_not_overwrite(self):
        value = self.init()
        with self.assertRaises(ValueError):
            initialize(
                self.path, self.target, "wrong-device", remote_path=self.remote
            )
        with patch.object(self.request, "return_value", dict(device="wrong")):
            with self.assertRaises(ValueError):
                initialize(
                    self.path,
                    self.target,
                    token_stdin=True,
                    remote_path=self.remote,
                    server_url="https://example.test",
                )
        self.assertEqual(identity.load_identity(self.path), value)

    def test_scalar_formats_and_duplicate_id(self):
        for scalar in ("test-device", "'test-device'", '"test-device" # comment'):
            (self.target / "installation.yaml").write_text(
                f"installation_id: {scalar}\n"
            )
            self.assertEqual(identity.installation_id(self.target), "test-device")
        (self.target / "installation.yaml").write_text(
            "installation_id: first\ninstallation_id: second\n"
        )
        with self.assertRaises(ValueError):
            identity.installation_id(self.target)

    def test_symlink_refused(self):
        try:
            self.path.symlink_to(self.root / "other.json")
        except OSError as exc:
            if getattr(exc, "winerror", None) == 1314:
                self.skipTest("Windows 未授予符号链接创建权限")
            raise
        with self.assertRaises(ValueError):
            identity.load_identity(self.path)

    def test_cli_init_registers_and_exits_before_sync(self):
        argv = [
            "sync.py",
            "init","--config-dir",str(self.root/"profile"),
            "--server-url",
            "https://example.test",
            "--remote-config",
            str(self.remote),
            "--token-stdin",
            "--device-config",
            str(self.path),
            "--target",
            str(self.target),
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(sys, "stdin", io.StringIO(self.token + "\n")),
            patch.object(remote, "synchronize") as synchronize,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cli.main(), 0)
            synchronize.assert_not_called()
        self.assertNotEqual(identity.load_identity(self.path)["token"], self.token)

    def test_cli_uses_saved_identity_token_and_target(self):
        self.init()
        cfg = {
            "enabled": True,
            "url": "https://example.test/rime/v1/state",
            "interval_seconds": 60,
            "retry_seconds": 30,
            "timeout_seconds": 30, "token_refresh_seconds":0,"auto_expand_dictionaries":False,
        }
        remote_path = self.root / "remote.json"
        remote_path.write_text(json.dumps(cfg))
        argv = [
            "rime-sync","run","--config-dir",str(self.root/"profile"),
            "--device-config",
            str(self.path),
            "--remote-config",
            str(remote_path),
            "--state-dir",
            str(self.root / "state"),
            "--dry-run",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(remote, "synchronize", return_value="planned") as synchronize,
            patch("client.resources.update.update"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(cli.main(), 0)
            args = synchronize.call_args.args
            self.assertEqual(
                args[0]["token"], identity.load_identity(self.path)["token"]
            )
            self.assertEqual(args[4], "test-device")
            self.assertEqual(args[3], self.target / "sync")
            self.assertEqual(args[2], self.target)

    def test_file_token_header(self):
        self.request.side_effect = original_request
        response = io.BytesIO(b"{}")
        response.status = 200
        response.headers={"X-Rime-Sync-Version":"1.2.0"}
        config = {
            "url": "https://example.test/rime/v1/state",
            "token": self.token,

            "timeout_seconds": 10,
        }
        with (
            patch.dict(os.environ, {"TEST_RIME_TOKEN": "old-token-" + "y" * 40}),
            patch.object(urllib.request, "build_opener") as opener,
        ):
            opener.return_value.open.return_value = response
            http_transport.request(config, "GET")
            sent = opener.return_value.open.call_args.args[0]
            self.assertEqual(sent.get_header("Authorization"), "Bearer " + self.token)
