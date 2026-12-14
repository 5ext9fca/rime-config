from server.api.application import application
from server.identity.authentication import require
from server.settings import load
from server.errors import APIError
"""Authenticated, revision-checked Rime state storage behind a TLS reverse proxy."""
import base64
from contextlib import closing
import binascii
import time
import json
import os
from pathlib import Path
import sqlite3
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.shared import HEADER, INFO, __version__, compatible
from server import credentials, database, scopes, backups
from server.shared import load_scope, phrase_files
from server.shared import component, validate_snapshot


def decode(value):
    if not isinstance(value, str):
        raise ValueError('Expected base64 string')
    try:
        data = base64.b64decode(value, validate=True)
        data.decode('utf-8-sig')
        return data
    except (binascii.Error, UnicodeError) as exc:
        raise ValueError('Expected base64 UTF-8 text') from exc


def create_app(settings_path=None):
    settings,db_path,scope_path=load(settings_path)
    users=settings["users"]
    auto_expand=settings["auto_expand_dictionaries"]
    max_dictionaries=settings["max_dictionaries"]
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute('PRAGMA journal_mode=WAL')
        existing = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if existing and not {"states","credentials","enrollment","reserved_tokens","registration_limit","dictionary_scopes","maintenance"} <= existing:
            raise ValueError("Unsupported database schema")
        database.initialize(db)
        db.execute('CREATE TABLE IF NOT EXISTS states (user TEXT PRIMARY KEY, revision INTEGER NOT NULL, payload TEXT NOT NULL)')

    def transact(device, token, patch=None):
        scope = load_scope(scope_path)
        configs = set(phrase_files(scope))
        with closing(sqlite3.connect(db_path, timeout=20)) as db, db:
            db.execute('BEGIN IMMEDIATE' if patch is not None else 'BEGIN')
            device,_=require(db,users,token)
            if auto_expand and scope['dictionaries']['enabled']:
                scope['dictionaries']['names'] = sorted(set(scope['dictionaries']['names']) | {r[0] for r in db.execute('SELECT name FROM dictionary_scopes WHERE user=?',(device['user'],))})
            names = set(scope['dictionaries']['names']) if scope['dictionaries']['enabled'] else set()
            scopes.check(names,max_dictionaries)
            row = db.execute('SELECT revision, payload FROM states WHERE user=?', (device['user'],)).fetchone()
            revision, state = (row[0], json.loads(row[1])) if row else (0, {'configuration': {}, 'dictionaries': {}})
            if patch is not None:
                if not isinstance(patch, dict) or set(patch) != {'base_revision', 'configuration', 'dictionaries'}:
                    raise APIError(400, 'Invalid patch fields')
                if type(patch['base_revision']) is not int or patch['base_revision'] < 0:
                    raise APIError(400, 'Invalid base_revision')
                if patch['base_revision'] != revision:
                    raise APIError(409, 'Revision changed; pull and merge again')
                if not isinstance(patch['configuration'], dict) or not isinstance(patch['dictionaries'], dict):
                    raise APIError(400, 'Expected patch maps')
                for name, value in patch['configuration'].items():
                    if name not in configs:
                        raise APIError(403, 'Configuration is outside server scope')
                    if value is not None:
                        decode(value)
                for name, value in patch['dictionaries'].items():
                    if name not in names:
                        raise APIError(403, 'Dictionary is outside server scope')
                    validate_snapshot(decode(value), device['device'], name)
                before = json.dumps(state, sort_keys=True)
                state['configuration'].update(patch['configuration'])
                if patch['dictionaries']:
                    state['dictionaries'].setdefault(device['device'], {}).update(patch['dictionaries'])
                payload = json.dumps(state, sort_keys=True)
                if len(payload.encode()) > settings['max_state_bytes']:
                    raise APIError(413, 'User state quota exceeded')
                if payload != before:
                    revision += 1
                    db.execute('INSERT INTO states VALUES (?, ?, ?) ON CONFLICT(user) DO UPDATE SET revision=excluded.revision,payload=excluded.payload', (device['user'], revision, payload))
            return {'revision': revision, 'user': device['user'], 'device': device['device'], 'scope': scope,
                    'configuration': {k: v for k, v in state['configuration'].items() if k in configs},
                    'dictionaries': {owner: {k: v for k, v in values.items() if k in names} for owner, values in state['dictionaries'].items()}}

    return application(settings,db_path,scope_path,transact)
