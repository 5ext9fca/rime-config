import sqlite3
from unittest.mock import patch
from test_server_remote import ServerFixture
from server.app import create_app
import json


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


from contextlib import closing
from server.storage import migration, schema, inspection
from test_server_remote import encoded, snapshot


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
                            dict(configuration=config, dictionaries={"empty": {}})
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
