import io
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from unittest.mock import Mock, patch
import sys
from test_server_remote import ServerFixture
from server import credentials, database, devices
from client.resources import policy as third_party, upstream, transaction
from client.resources.update import update
from client.sync.registration import initialize
from client.transport.remote_errors import RemoteError
from client.storage.filesystem import atomic_stream


class Registration(ServerFixture):
    def admin(self, *args):
        output = io.StringIO()
        with (
            patch.object(
                sys, "argv", ["server","devices", *args, "--settings", str(self.settings_path)]
            ),
            redirect_stdout(output),
        ):
            from server.__main__ import main
            self.assertEqual(main(),0)
        return output.getvalue().strip()

    def register(self, secret, device="new", token="n" * 48):
        return self.call(
            "POST",
            dict(device=device, token=token),
            route="/rime/v1/devices/register",
            headers={"HTTP_AUTHORIZATION": "Bearer " + secret},
        )[0]

    def test_register(self):
        root = self.admin("rotate", "hx")
        self.assertEqual(self.register("a" * 40), 401)
        self.assertEqual(
            self.call(headers={"HTTP_AUTHORIZATION": "Bearer " + root})[0], 401
        )
        self.assertEqual(self.register(root, token=root), 409)
        self.assertEqual(self.register(root), 200)
        self.assertEqual(self.register(root), 200)
        self.assertEqual(self.register(root, "NEW", "m" * 48), 409)
        second = self.admin("rotate", "hx")
        self.assertEqual(self.register(root), 401)
        auth = {"HTTP_AUTHORIZATION": "Bearer " + "n" * 48}
        self.assertEqual(self.call(headers=auth)[1]["user"], "hx")
        self.admin("revoke", "hx", "new")
        self.assertEqual(self.call(headers=auth)[0], 401)
        self.assertEqual(self.register(second), 409)
        self.admin("release", "hx", "new")
        self.assertEqual(self.register(second), 409)
        self.assertEqual(self.register(second, token="m" * 48), 200)

    def test_concurrent_registration(self):
        from concurrent.futures import ThreadPoolExecutor

        secret = self.admin("rotate", "hx")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda token: self.register(secret, "same", token),
                    ["x" * 40, "y" * 40],
                )
            )
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(sorted(self.call(device=d)[0] for d in "xy"), [200, 401])

    def test_lost_response(self):
        root = self.admin("rotate", "hx")
        target = self.root / "rime"
        target.mkdir()
        (target / "installation.yaml").write_text("installation_id: demo")
        path = self.root / "device.local.json"
        tokens = []

        def send(config, method, payload):
            self.assertEqual(self.register(config["token"], **payload), 200)
            tokens.append(payload["token"])
            if len(tokens) == 1:
                raise RemoteError()
            return dict(status="registered", user="hx", device="demo")

        with (
            patch("client.transport.http_transport.request", send),
            patch.object(sys, "stdin", io.StringIO((root + "\n") * 2)),
        ):

            def run():
                return initialize(
                    path,
                    target,
                    token_stdin=True,
                    remote_path=self.root / "remote.json",
                    server_url="https://example.test",
                )

            with self.assertRaises(ValueError):
                run()
            self.assertFalse(path.exists())
            self.assertEqual(run()["token"], tokens[0])
            self.assertEqual(tokens[0], tokens[1])
        for p in self.root.glob("*.json"):
            self.assertNotIn(root, p.read_text())


class Resources(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        root = Path(t.name)
        self.target = root / "target"
        self.target.mkdir()
        self.state = root / "state"
        self.file = self.target / "default.yaml"
        cfg = third_party.load_config(
            Path(__file__).resolve().parents[1] / "third-party.json", []
        )
        cfg["model"]["enabled"] = False
        cfg["source"]["files"] = ["default.yaml"]
        self.cfg = cfg
        self.executor = Mock()
        self.executor.observe_idle.return_value.permits_maintenance = True
        self.deployer = Mock(return_value="success")
        self.data = b"config_version: 2"

        def index(_):
            sha = hashlib.sha1(
                b"blob " + str(len(self.data)).encode() + b"\0" + self.data
            ).hexdigest()
            return "f" * 40, {"default.yaml": dict(sha=sha, size=len(self.data))}

        for mock in (
            patch.object(upstream, "github_index", index),
            patch.object(upstream, "get_bytes", lambda *args: self.data),
            patch("client.maintenance.lock.Path.home", return_value=root),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def update(self, **kw):
        return update(
            self.cfg,
            self.target,
            self.state,
            self.executor,
            dict(enabled=True, idle_seconds=30),
            self.deployer,
            force=True,
            **kw,
        )

    def test_cli_check_then_adopt_once(self):
        from client.cli import main
        import json

        root = self.target.parent
        cfg = root / "config.json"
        cfg.write_text(json.dumps(self.cfg))
        (self.target / "installation.yaml").write_text("installation_id: demo")
        self.file.write_bytes(b"local")
        self.executor.deploy.return_value = {"status": "success"}

        def run(action):
            args = [
                "rime-sync","resources",action,"--config-dir",str(root/"profile"),
                "--third-party-config",
                str(cfg),
                "--target",
                str(self.target),
                "--state-dir",
                str(root / "state"),
                "--device-config",
                str(root / "device.local.json"),
            ]
            with (
                patch.object(sys, "argv", args),
                patch(
                    "client.platforms.platform_execution.get_executor",
                    return_value=self.executor,
                ),
            ):
                self.assertEqual(main(), 0)

        run("check")
        self.executor.deploy.assert_not_called()
        self.assertEqual(self.file.read_bytes(), b"local")
        run("adopt")
        self.executor.deploy.assert_called_once()
        self.assertEqual(self.file.read_bytes(), self.data)

    def test_adoption_and_drift(self):
        self.file.write_bytes(b"local")
        with self.assertRaises(third_party.RefreshError):
            self.update()
        self.assertEqual(self.update(check=True), "checked")
        self.file.write_bytes(b"changed")
        with self.assertRaises(third_party.RefreshError):
            self.update(adopt=True)
        self.assertEqual(self.file.read_bytes(), b"changed")
        self.update(check=True)
        self.executor.observe_idle.return_value.permits_maintenance = False
        self.assertEqual(self.update(adopt=True), "deferred")
        self.executor.observe_idle.return_value.permits_maintenance = True
        self.assertEqual(self.update(), "updated")
        self.assertEqual(self.file.read_bytes(), self.data)
        self.assertEqual(self.update(), "unchanged")
        self.deployer.assert_called_once()

    def test_rollback_and_recovery(self):
        self.update()
        previous = self.file.read_bytes()
        self.data = b"config_version: 3"
        self.deployer.side_effect = [
            ValueError("broken"),
            ValueError("recovery failed"),
        ]
        with self.assertRaises(third_party.RefreshError):
            self.update()
        self.assertEqual(self.file.read_bytes(), previous)
        self.assertTrue((self.state / "transaction.json").exists())
        transaction.recover(self.target, self.state, lambda: "success")
        self.assertFalse((self.state / "transaction.json").exists())

    def test_recovery_waits_for_writer_and_rechecks_idle(self):
        from client.storage.file_lock import lock_exclusive
        self.deployer.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.update()
        with (self.state / 'lock').open('a') as lock:
            lock_exclusive(lock)
            with self.assertRaises(OSError):
                transaction.resume(self.target, self.state, self.deployer, lambda: True)
        self.assertFalse(transaction.resume(self.target, self.state, self.deployer,
                                            Mock(side_effect=[True, False])))
        self.assertTrue(transaction.pending(self.state))
        self.assertTrue(transaction.resume(self.target, self.state, lambda: 'success', lambda: True))
        self.assertFalse(self.file.exists())

    def test_interrupted_new_install(self):
        self.deployer.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.update()
        transaction.recover(self.target, self.state, lambda: "success")
        self.assertFalse(self.file.exists())

    def test_model_cache_and_missing_digest(self):
        import json

        data = b"binary\x00model"
        asset = dict(
            name=third_party.MODEL,
            id=12,
            size=len(data),
            digest="sha256:" + hashlib.sha256(data).hexdigest(),
        )
        response = io.BytesIO(data)
        response.url = "https://example.test/asset"
        with (
            patch.object(
                upstream,
                "get_bytes",
                side_effect=lambda *args: json.dumps(dict(assets=[asset])).encode(),
            ),
            patch.object(
                upstream.urllib.request, "urlopen", return_value=response
            ) as download,
        ):
            for _ in range(2):
                upstream.model(self.cfg, self.state, self.target)
            download.assert_called_once()
            asset["digest"] = None
            with self.assertRaises(ValueError):
                upstream.model(self.cfg, self.state, self.target)
        self.assertEqual((self.state / third_party.MODEL).read_bytes(), data)

    def test_bad_model(self):
        self.file.write_bytes(b"old")
        with self.assertRaises(ValueError):
            atomic_stream(self.file, io.BytesIO(b"bad"), 3, "0" * 64)
        self.assertEqual(self.file.read_bytes(), b"old")
        self.assertTrue(third_party.seed("lua/cold_word_drop/drop_words.lua"))
        for n in [
            "custom_phrase.txt",
            "lua/hx_preferences.lua",
            "default.custom.yaml",
            "grammar.yaml",
        ]:
            self.assertFalse(third_party.allowed(n))
