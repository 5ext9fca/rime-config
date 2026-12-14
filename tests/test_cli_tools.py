import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

from client.cli import main, parse_args
from client.services.definition import command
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
                ["migrate"],
                ["run", "--native-sync-command", "[]"],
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
                ["devices", "migrate"],
                ["devices", "release", "u"],
                ["backup", "watch", "--force"],
                ["backup", "--health"],
            ]:
                with self.assertRaises(SystemExit) as e:
                    admin(action)
                self.assertEqual(e.exception.code, 2)

    def test_backup_commands(self):
        with patch("server.management.backup.healthy", return_value=True) as healthy:
            self.assertEqual(admin(["backup", "health", "--poll-seconds", "20"]), 0)
            self.assertEqual(healthy.call_args.args[1], 20)
        with (
            patch(
                "server.management.backup.tick", return_value={"status": "success"}
            ) as tick,
            patch("server.management.backup.signal.signal"),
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
