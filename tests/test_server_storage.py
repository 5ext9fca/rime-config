import sqlite3
from unittest.mock import patch
from test_server_remote import ServerFixture
from server.app import create_app
import json

class Regression(ServerFixture):
    def test_reader_and_scope(self):
        self.settings.update(auto_expand_dictionaries=True)
        self.settings_path.write_text(json.dumps(self.settings))
        self.app=create_app(self.settings_path)
        with sqlite3.connect(self.root/'state.sqlite3') as db:
            db.execute("INSERT INTO dictionary_scopes VALUES ('hx','RIME_ICE')")
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            self.assertEqual(self.call(device='c')[0],200)
            self.assertEqual(self.call()[0],503)
            db.rollback()
            db.execute("DELETE FROM dictionary_scopes")
        self.assertEqual(self.call()[0],200)

    def test_single_response(self):
        calls=[]
        def fail(status,headers):
            calls.append(status)
            raise OSError()
        with self.assertRaises(OSError):
            self.app({'PATH_INFO':'/healthz','REQUEST_METHOD':'GET'},fail)
        self.assertEqual(len(calls),1)
