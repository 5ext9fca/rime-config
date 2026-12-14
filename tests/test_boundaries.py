import json
import sys
from unittest.mock import Mock, patch
from test_server_remote import ServerFixture
from client.application.workflow import run_cycle
from client.cli import main, parse_args
from client.native.manager import FullNativeSync
from client.platforms.platform_execution import UnixExecutor
from client.project import configure
from client.sync.cloud import synchronize, RemoteError


class Boundaries(ServerFixture):
    def setUp(self):
        super().setUp()
        self.target = self.root / "target"
        self.target.mkdir()
        self.state = self.root / "state"
        self.sync = self.target / "sync"
        self.args = parse_args(
            [
                "run",
                "--config-dir",
                str(self.root / "cfg"),
                "--target",
                str(self.target),
            ]
        )
        configure(self.args, False)

    def test_wrong_device_dictionary_only(self):
        (self.target / "installation.yaml").write_text("installation_id: other")
        self.scope["configuration"]["enabled"] = False
        send = Mock(return_value=self.call()[1])
        with self.assertRaises(RemoteError):
            synchronize(
                dict(
                    enabled=True,
                    url="https://example.test/rime/v1/state",
                    interval_seconds=10,
                    retry_seconds=1,
                ),
                self.scope,
                self.target,
                self.sync,
                "a",
                self.state,
                transport=send,
            )
        send.assert_not_called()

    def native(self):
        executor = Mock(platform="linux")
        executor.observe_idle.return_value.state = "idle"
        return FullNativeSync(
            self.target,
            self.sync,
            "a",
            self.root / "scope.json",
            self.state,
            builtin=True,
            executor=executor,
        )

    def test_failed_receipt(self):
        native = self.native()
        native.executor.native.return_value = {"status": "failed"}
        with self.assertRaises(ValueError):
            native.run(["rime_ice"])
        self.assertFalse(native.publish_allowed)

    def test_late_inventory(self):
        native = self.native()
        native.executor.native.return_value = {"status": "deferred"}
        with (
            patch("client.native.manager.native_names", return_value={"late"}),
            self.assertRaises(ValueError),
        ):
            native.run(["rime_ice"])
        native.executor.native.assert_not_called()

    def test_bad_wrapper(self):
        (self.root / "receipt.json").write_text('{"status":"success","names":"a"}')
        with patch("subprocess.run"), self.assertRaises(ValueError):
            UnixExecutor("linux").native(
                argv=[sys.executable],
                deployer=None,
                target=self.target,
                sync_dir=self.sync,
                device="a",
                names={"a"},
                session=self.root,
                idle_seconds=30,
            )

    def test_server_manifest(self):
        (self.root / "scope.json").write_text("{")
        self.assertEqual(self.call()[0], 503)

    def test_discovery_without_valid_token(self):
        identity = self.root / "bad.json"
        identity.write_text("{}")
        self.assertEqual(
            main(
                [
                    "target",
                    "discover",
                    "--target",
                    str(self.target),
                    "--device-config",
                    str(identity),
                    "--dry-run",
                ]
            ),
            0,
        )

    def test_recovery_failure(self):
        def fail(*args):
            report = json.loads((self.state / "workflow-result.json").read_bytes())
            self.assertTrue(all(s["status"] == "pending" for s in report["steps"]))
            raise ValueError("failed")

        with (
            patch("client.application.stages.transaction.pending", return_value=True),
            patch(
                "client.application.stages.transaction.resume", side_effect=fail
            ) as resume,
            patch(
                "client.resources.policy.load_config",
                return_value={"enabled": False, "source": {"files": []}},
            ),
        ):
            self.assertEqual(
                run_cycle(
                    self.args,
                    self.target,
                    self.state,
                    self.args.device_config,
                    False,
                    False,
                    None,
                ),
                1,
            )
        resume.assert_called_once()

    def test_receipt_cannot_replace_session_binding(self):
        from client.deployment.manager import deploy

        executor = Mock()
        executor.deploy.return_value = {
            "status": "success",
            "session": "foreign",
            "target": "other",
            "retry_at": 0,
        }
        policy = {"enabled": True, "retry_seconds": 60}
        self.assertEqual(
            deploy(
                self.target, ["default.yaml"], self.state, policy, executor, now=100
            ),
            "success",
        )
        record = json.loads((self.state / "deployment.json").read_bytes())
        self.assertEqual(record["target"], str(self.target))
        self.assertNotEqual(record["session"], "foreign")
        self.assertEqual(record["retry_at"], 160)

    def test_failed_native_session_stays_quarantined(self):
        native = self.native()
        with (
            patch.object(native, "execute", return_value={"status": "failed"}),
            self.assertRaises(ValueError),
        ):
            native.run(["rime_ice"])
        self.assertTrue(
            json.loads((self.state / "schedule.json").read_bytes())["unsafe"]
        )
