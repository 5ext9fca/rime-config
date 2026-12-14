import io
import json
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import urlsplit

from test_server_remote import ServerFixture, snapshot

from client.sync import cloud
from client.transport import http_transport
from client.version import HEADER, __version__


class Interaction(ServerFixture):
    def setUp(self):
        super().setUp()
        self.config = {
            "enabled": True,
            "url": "https://example.test/rime/v1/state",
            "token": "a" * 40,
            "timeout_seconds": 1,
            "retry_seconds": 10,
            "interval_seconds": 60,
            "auto_expand_dictionaries": True,
        }
        self.target = self.root / "target"
        self.target.mkdir()
        (self.target / "installation.yaml").write_text("installation_id: a")
        self.phrase = self.target / "custom_phrase.txt"
        self.phrase.write_text("first")

    def sync(self, send, native=None):
        return cloud.synchronize(
            self.config,
            self.scope,
            self.target,
            self.target / "sync",
            "a",
            self.root / "state",
            force=True,
            transport=send,
            native=native,
        )

    def test_first_expansion_binds_identity_and_revision(self):
        for change in ({"user": "other"}, {"revision": 1}, {"device": "b"}):
            first = dict(self.call()[1], revision=2)
            first["scope"]["dictionaries"]["names"] = []
            second = dict(self.call()[1], revision=2)
            second.update(change)
            send = Mock(side_effect=[first, {"names": ["rime_ice"]}, second])
            native = Mock()
            with self.assertRaises(cloud.RemoteError):
                self.sync(send, native)
            native.run.assert_not_called()
            self.assertEqual(send.call_count, 3)

    def test_paused_phrase_survives_dictionary_commit(self):
        send = self.transport("a")

        def lost(config, method, payload=None):
            result = send(config, method, payload)
            if method == "PATCH":
                raise cloud.RemoteError()
            return result

        with self.assertRaises(cloud.RemoteError):
            self.sync(lost)
        self.phrase.write_text("second")
        self.scope["configuration"]["enabled"] = False
        path = self.target / "sync/a/rime_ice.userdb.txt"
        path.parent.mkdir(parents=True)
        path.write_bytes(snapshot("a"))
        pending = self.root / "state/pending.json"
        for _ in range(2):
            self.sync(send)
            self.assertIn(
                self.phrase.name, json.loads(pending.read_bytes())["configuration"]
            )
        self.scope["configuration"]["enabled"] = True
        self.sync(send)
        self.assertFalse(pending.exists())
        self.assertEqual(
            self.call()[1]["configuration"][self.phrase.name], cloud.encode(b"second")
        )

    def test_conflict_is_operation_specific(self):
        with (
            patch.object(http_transport, "probe"),
            patch("urllib.request.build_opener") as opener,
        ):
            for suffix, method, expected in (
                ("token/refresh", "POST", "RotationConflict"),
                ("devices/register", "POST", "RegistrationConflict"),
                ("state", "PATCH", "RevisionChanged"),
            ):
                url = self.config["url"].removesuffix("state") + suffix
                opener.return_value.open.side_effect = HTTPError(
                    url, 409, "Conflict", {HEADER: __version__}, None
                )
                with self.assertRaises(cloud.RemoteError) as caught:
                    http_transport.request(dict(self.config, url=url), method, {})
                self.assertEqual(type(caught.exception).__name__, expected)

    def test_urllib_to_wsgi(self):
        from client.transport.api import RemoteClient
        from client.transport.remote_errors import (
            RegistrationConflict,
            RotationConflict,
            ScopeError,
        )
        from server.app import create_app
        from server.identity.administration import manage

        routes = []

        def dispatch(request, timeout):
            path = urlsplit(request.full_url).path
            method = request.get_method()
            routes.append((method, path))
            headers = {k.lower(): v for k, v in request.header_items()}
            self.assertEqual(headers[HEADER.lower()], __version__)
            if path == "/rime/v1/version":
                self.assertNotIn("authorization", headers)
            elif method != "GET":
                self.assertEqual(routes[-2], ("GET", "/rime/v1/version"))
            raw = request.data or b""
            env = {
                "PATH_INFO": path,
                "REQUEST_METHOD": method,
                "HTTP_AUTHORIZATION": headers.get("authorization", ""),
                "HTTP_X_RIME_SYNC_VERSION": headers[HEADER.lower()],
                "CONTENT_TYPE": headers.get("content-type", ""),
                "CONTENT_LENGTH": str(len(raw)),
            }
            env["wsgi.input"] = io.BytesIO(raw)
            reply = []
            data = b"".join(
                self.app(
                    env,
                    lambda status, h: reply.append((int(status.split()[0]), dict(h))),
                )
            )
            status, h = reply[0]
            if status >= 400:
                raise HTTPError(request.full_url, status, "error", h, io.BytesIO(data))
            response = io.BytesIO(data)
            response.status = status
            response.headers = h
            return response

        (enrollment,) = manage(self.root / "state.sqlite3", "hx", "rotate", None)
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = dispatch
            registration = RemoteClient(dict(self.config, token=enrollment))
            registration.probe_version()
            registration.register("new", "n" * 40)
            with self.assertRaises(RegistrationConflict):
                registration.register("new", "m" * 40)
            config = dict(self.config, token="n" * 40)
            api = RemoteClient(config)
            api.refresh_token("r" * 40)
            config["token"] = "r" * 40
            with self.assertRaises(RotationConflict):
                api.refresh_token("t" * 40)
            with self.assertRaises(ScopeError):
                api.expand_dictionaries(["new_name"])
            self.settings["auto_expand_dictionaries"] = True
            self.settings_path.write_text(json.dumps(self.settings))
            self.app = create_app(self.settings_path)
            api.expand_dictionaries(["new_name"])
            state = api.get_state()
            self.assertIn("new_name", state["scope"]["dictionaries"]["names"])
            result = api.patch_state(
                0,
                {self.phrase.name: cloud.encode(b"phrase")},
                {"rime_ice": cloud.encode(snapshot("new"))},
            )
            self.assertEqual(result, api.get_state())
            with self.assertRaises(cloud.RevisionChanged):
                api.patch_state(0, {}, {})

    def test_invalid_state_rejected_before_native(self):
        from client.transport.remote_errors import ProtocolError

        for change in (
            {"revision": True},
            {"scope": {}},
            {"configuration": []},
            {"dictionaries": {"a": []}},
            {"user": None},
        ):
            native = Mock()
            with self.assertRaises(ProtocolError):
                self.sync(Mock(return_value=dict(self.call()[1], **change)), native)
            native.run.assert_not_called()

    def test_pending_deletion_survives_pause(self):
        send = self.transport("a")
        self.sync(send)
        self.phrase.unlink()

        def lost(config, method, payload=None):
            result = send(config, method, payload)
            if method == "PATCH":
                raise cloud.RemoteError()
            return result

        with self.assertRaises(cloud.RemoteError):
            self.sync(lost)
        self.scope["configuration"]["enabled"] = False
        self.sync(send)
        pending = self.root / "state/pending.json"
        self.assertIsNone(
            json.loads(pending.read_bytes())["configuration"][self.phrase.name]
        )
        self.phrase.write_text("recreated")
        self.scope["configuration"]["enabled"] = True
        self.sync(send)
        self.assertFalse(pending.exists())
        self.assertEqual(
            self.call()[1]["configuration"][self.phrase.name],
            cloud.encode(b"recreated"),
        )
