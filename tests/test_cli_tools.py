import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from client.cli import main, parse_args
from client.project import POLICIES, template
from client.services.service import command
from server.__main__ import main as admin


class ToolTests(unittest.TestCase):
    def test_root_and_scoping(self):
        with (
            contextlib.redirect_stdout(io.StringIO()) as out,
            patch("client.application.runtime.run") as run,
        ):
            self.assertEqual(main([]), 0)
            run.assert_not_called()
            self.assertIn("常用示例", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            for action in [
                ["--watch"],
                ["--init"],
                ["sync", "--token-stdin"],
                ["watch", "--resolve", "local"],
                ["service", "install", "--sync-on-start"],
                ["resources", "check", "--dry-run"],
                ["service", "status", "--dry-run"],
                ["run", "--tar", "test"],
            ]:
                with self.assertRaises(SystemExit) as e:
                    main(action)
                self.assertEqual(e.exception.code, 2)
            for action in [
                ["devices", "migrate", "x"],
                ["devices", "release", "u"],
                ["backup", "watch", "--force"],
                ["backup", "--health"],
            ]:
                with self.assertRaises(SystemExit) as e:
                    admin(action)
                self.assertEqual(e.exception.code, 2)

    def test_backup_commands(self):
        with patch("server.backup_worker.healthy", return_value=True) as healthy:
            self.assertEqual(admin(["backup", "health", "--poll-seconds", "20"]), 0)
            self.assertEqual(healthy.call_args.args[1], 20)
        with (
            patch(
                "server.backup_worker.tick", return_value={"status": "success"}
            ) as tick,
            patch("server.backup_worker.signal.signal"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(admin(["backup", "run", "--force"]), 0)
            self.assertTrue(tick.call_args.args[1])

    def test_service_roundtrip(self):
        a = parse_args(
            ["service", "install", "--native-sync-builtin", "--interval", "8"]
        )
        for preview in (False, True):
            argv = command(a, a.config_dir, Path.home(), preview=preview)
            parsed = parse_args(argv[5:])
            self.assertEqual(parsed.command, "run" if preview else "watch")
            self.assertEqual(parsed.dry_run, preview)
            self.assertTrue(parsed.native_sync_builtin)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def migration(self):
        old = self.root / "legacy"
        new = self.root / "new"
        state = self.root / "state"
        target = self.root / "target"
        for d in [old / "config", state / "remote", target]:
            d.mkdir(parents=True)
        for n in POLICIES.values():
            shutil.copyfile(template(n), old / n)
        (old / "config/custom_phrase.txt").write_bytes(b"phrase")
        (target / "installation.yaml").write_text("installation_id: test")
        (old / "device.local.json").write_text(
            json.dumps(
                dict(
                    version=1,
                    target=str(target),
                    installation_id="test",
                    token="q" * 40,
                )
            )
        )
        (state / "manifest.json").write_text(
            json.dumps(
                dict(
                    source=str(old / "config"),
                    target=str(target),
                    files=["custom_phrase.txt"],
                )
            )
        )
        remote = json.loads((old / "remote.json").read_text())
        remote.update(enabled=True, url="https://example.test/rime/v1/state")
        (old / "remote.local.json").write_text(json.dumps(remote))
        for f in ["pending", "baseline"]:
            (state / "remote" / (f + ".json")).write_text(
                json.dumps(
                    dict(
                        binding=[
                            remote["url"],
                            "test",
                            str(old / "config"),
                            str(target / "sync"),
                        ],
                        revision=23,
                    )
                )
            )
        return [
            "migrate",
            "--from",
            str(old),
            "--config-dir",
            str(new),
            "--state-dir",
            str(state),
            "--remote-config",
            str(old / "remote.local.json"),
        ]

    @patch("client.application.migration.stopped")
    def test_relocate(self, stop):
        cmd = self.migration()
        self.assertEqual(main(cmd + ["--dry-run"]), 0)
        stop.assert_not_called()
        new = self.root / "new"
        self.assertFalse(new.exists())
        self.assertEqual(main(cmd), 0)
        self.assertEqual(main(cmd), 0)
        self.assertFalse((new / "config").exists())
        self.assertEqual(
            (self.root / "state/direct-migration/previous.txt").read_bytes(), b"phrase"
        )
        self.assertEqual(
            (new / "remote.json").read_bytes(),
            (self.root / "legacy/remote.local.json").read_bytes(),
        )
        for name in ["pending", "baseline"]:
            data = json.loads(
                (self.root / "state/remote" / (name + ".json")).read_bytes()
            )
            self.assertEqual(data["binding"][2], str(self.root / "target"))
            self.assertEqual(data["revision"], 23)

    @patch("client.application.migration.stopped")
    def test_rollback(self, stop):
        cmd = self.migration()
        with patch(
            "client.application.migration.verify_phrase",
            side_effect=ValueError("fault"),
        ):
            self.assertEqual(main(cmd), 1)
        self.assertFalse((self.root / "new/device.local.json").exists())
        self.assertEqual(
            json.loads((self.root / "state/manifest.json").read_bytes())["source"],
            str(self.root / "legacy/config"),
        )
        self.assertEqual(main(cmd), 0)

    @patch("client.application.migration.stopped")
    def test_installed_migration_retries_cleanup_without_replacing_live_file(
        self, stop
    ):
        cmd = self.migration()
        profile = self.root / "legacy"
        target = self.root / "target/custom_phrase.txt"
        target.write_bytes(b"actual")
        other = profile / "config/unrelated"
        other.write_bytes(b"other")
        args = ["migrate", "--config-dir", str(profile), *cmd[5:]]
        self.assertEqual(main(args + ["--dry-run"]), 0)
        self.assertFalse((self.root / "state/direct-migration").exists())
        with patch("client.application.migration.finish", side_effect=OSError("fault")):
            self.assertEqual(main(args), 1)
        self.assertEqual(main(args), 0)
        self.assertEqual(target.read_bytes(), b"actual")
        self.assertEqual(other.read_bytes(), b"other")
        self.assertFalse((profile / "config/custom_phrase.txt").exists())
        self.assertFalse((self.root / "state/manifest.json").exists())
        self.assertEqual(
            (self.root / "state/direct-migration/actual.txt").read_bytes(), b"actual"
        )
