import json
import sqlite3
from contextlib import closing
from unittest.mock import patch

from test_server_remote import ServerFixture, encoded, snapshot

from server.app import create_app
from server.storage import inspection, migration, schema


class Regression(ServerFixture):
    def test_reader_and_scope(self):
        self.settings.update(auto_expand_dictionaries=True)
        self.settings_path.write_text(json.dumps(self.settings))
        self.app = create_app(self.settings_path)
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute("INSERT INTO dictionary_scopes VALUES ('hx','RIME_ICE')")
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.call(device="c")[0], 200)
            self.assertEqual(self.call()[0], 503)
            db.rollback()
            db.execute("DELETE FROM dictionary_scopes")
        self.assertEqual(self.call()[0], 200)

    def test_single_response(self):
        calls = []

        def fail(status, headers):
            calls.append(status)
            raise OSError()

        with self.assertRaises(OSError):
            self.app({"PATH_INFO": "/healthz", "REQUEST_METHOD": "GET"}, fail)
        self.assertEqual(len(calls), 1)


class Migration(ServerFixture):
    def test_roundtrip(self):
        path = self.root / "state.sqlite3"
        self.settings["backups"]["enabled"] = False
        self.settings_path.write_text(json.dumps(self.settings))

        def run(target, dry=False):
            return migration.run(path, self.settings_path, target, dry)

        run(0)
        with closing(sqlite3.connect(path)) as db, db:
            for i, config in enumerate(
                [
                    {},
                    {"custom_phrase.txt": None},
                    {"custom_phrase.txt": ""},
                    {"old.yaml": encoded("history")},
                ]
            ):
                db.execute(
                    "INSERT INTO states VALUES(?,?,?)",
                    (
                        "hx" if i == 3 else f"off{i}",
                        i,
                        json.dumps(
                            {"configuration": config, "dictionaries": {"empty": {}}}
                        ),
                    ),
                )
        with self.assertRaises(schema.SchemaError):
            create_app(self.settings_path)
        self.assertEqual(run(1, True)["version"], 0)
        original = migration.convert

        def fail(*args):
            original(*args)
            raise OSError()

        with patch.object(migration, "convert", fail), self.assertRaises(OSError):
            run(1)
        self.assertEqual(run(None)["version"], 0)
        self.assertEqual(run(1)["version"], 1)
        self.assertNotIn("archive", run(1))
        self.app = create_app(self.settings_path)
        self.assertEqual(self.call()[1]["configuration"], {})
        args = (
            {"custom_phrase.txt": None},
            {"rime_ice": encoded(snapshot("a").decode())},
        )
        self.assertEqual(self.upload(3, *args)[1]["revision"], 4)
        self.assertEqual(self.upload(4, *args)[1]["revision"], 4)
        self.assertEqual(run(0)["version"], 0)
        with closing(sqlite3.connect(path)) as db:
            revision, state = inspection.read(db, "hx", 0)
            self.assertEqual(revision, 4)
            self.assertEqual(
                state["configuration"],
                dict(args[0], **{"old.yaml": encoded("history")}),
            )
            self.assertEqual(state["dictionaries"], {"empty": {}, "a": args[1]})
            for i, config in enumerate(
                [{}, {"custom_phrase.txt": None}, {"custom_phrase.txt": ""}]
            ):
                self.assertEqual(
                    inspection.read(db, f"off{i}", 0)[1]["configuration"], config
                )


class Transactions(ServerFixture):
    def test_failed_commit_rolls_back_registration(self):
        from server.identity.authentication import digest

        connect = sqlite3.connect
        with closing(connect(self.root / "state.sqlite3")) as db, db:
            db.execute("INSERT INTO enrollment VALUES(?,?)", ("hx", digest("x" * 40)))

        class Broken(sqlite3.Connection):
            def __exit__(self, *args):
                if self.execute(
                    "SELECT 1 FROM credentials WHERE device='new'"
                ).fetchone():
                    self.rollback()
                    raise sqlite3.OperationalError("commit failed")
                return super().__exit__(*args)

        with patch(
            "sqlite3.connect", lambda *a, **kw: connect(*a, **kw, factory=Broken)
        ):
            self.assertEqual(
                self.call(
                    "POST",
                    {"device": "new", "token": "n" * 48},
                    "x",
                    "/rime/v1/devices/register",
                )[0],
                503,
            )
        self.assertEqual(
            self.call(headers={"HTTP_AUTHORIZATION": "Bearer " + "n" * 48})[0], 401
        )

    def test_parallel_registration_and_cas(self):
        from concurrent.futures import ThreadPoolExecutor

        from server.identity.authentication import digest

        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute("INSERT INTO enrollment VALUES(?,?)", ("hx", digest("x" * 40)))

        def register(token):
            return self.call(
                "POST",
                {"device": "new", "token": token * 48},
                "x",
                "/rime/v1/devices/register",
            )[0]

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(register, "mn")), [200, 409])
            self.assertEqual(
                sorted(
                    pool.map(
                        lambda key: self.upload(
                            0, {"custom_phrase.txt": encoded(key)}, device=key
                        )[0],
                        "ab",
                    )
                ),
                [200, 409],
            )

    def test_only_changed_rows(self):
        def data(owner):
            return {"rime_ice": encoded(snapshot(owner).decode())}

        self.assertEqual(self.upload(0, {}, data("a"))[0], 200)
        self.assertEqual(self.upload(1, {}, data("b"), "b")[0], 200)
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute(
                "CREATE TRIGGER guard BEFORE UPDATE ON dictionary_snapshots WHEN OLD.device='b' BEGIN SELECT RAISE(ABORT,'unrelated write'); END"
            )
            self.assertEqual(self.upload(2, {"custom_phrase.txt": ""})[0], 200)
            changed = {"rime_ice": encoded(snapshot("a").decode() + "\n")}
            self.assertEqual(self.upload(3, {}, changed)[0], 200)
            db.execute(
                "CREATE TRIGGER no_revision BEFORE UPDATE ON user_states BEGIN SELECT RAISE(ABORT,'repeated write'); END"
            )
            self.assertEqual(self.upload(4, {}, changed)[1]["revision"], 4)

    def test_effective_limit_and_recovery(self):
        self.settings.update(auto_expand_dictionaries=True, max_dictionaries=1)
        self.settings_path.write_text(json.dumps(self.settings))
        self.app = create_app(self.settings_path)

        def extend(names):
            return self.call(
                "POST", {"names": names}, route="/rime/v1/scope/dictionaries"
            )[0]

        self.assertEqual(extend(["rime_ice", "rime_ice"]), 200)
        self.assertEqual(extend(["extra"]), 400)
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db, db:
            db.execute("INSERT INTO dictionary_scopes VALUES('hx','extra')")
        self.assertEqual(extend(["extra"]), 503)
        self.assertEqual(self.upload()[0], 503)
        self.assertEqual(self.call(device="c")[0], 200)
        self.settings["max_dictionaries"] = 2
        self.settings_path.write_text(json.dumps(self.settings))
        self.app = create_app(self.settings_path)
        self.assertEqual(self.call()[0], 200)

    def test_global_rate_limit(self):
        def attempt():
            return self.call("POST", {}, route="/rime/v1/devices/register")[0]

        with patch("server.identity.registration.time.time", return_value=1000):
            self.assertEqual([attempt() for _ in range(60)], [401] * 60)
            self.assertEqual(attempt(), 429)
        with patch("server.identity.registration.time.time", return_value=1060):
            self.assertEqual(attempt(), 401)

    def test_unknown_schema_rejected(self):
        path = self.root / "state.sqlite3"
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE unknown(x)")
        with self.assertRaises(schema.SchemaError):
            migration.run(path, self.settings_path, 0)
        self.assertEqual(self.call(route="/healthz")[0], 503)
        self.assertFalse((self.root / "migration-archives").exists())

    def test_changed_config_invalidates_backup(self):
        from server.backup.service import tick
        from server.shared import load_scope

        def change(path):
            scope = load_scope(path)
            path.write_bytes(path.read_bytes() + b" ")
            return scope

        with (
            patch("server.backup.snapshot.load_scope", change),
            self.assertRaises(ValueError),
        ):
            tick(self.settings_path)
        self.assertFalse(list((self.root / "backups").glob("*.manifest.json")))
        self.assertEqual(tick(self.settings_path)["status"], "success")
