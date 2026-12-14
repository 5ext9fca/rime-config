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
from client.version import HEADER, INFO, __version__, compatible
from server import credentials, database, scopes, backups
from client.core.scope import load_scope, phrase_files
from client.core.dictionary_format import component, validate_snapshot


class APIError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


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
    path = Path(settings_path or os.environ.get('RIME_SETTINGS', '/config/settings.json'))
    settings = json.loads(path.read_text())
    required = {'database', 'scope', 'max_request_bytes', 'max_state_bytes', 'users'}
    if set(settings)!=required|{'auto_expand_dictionaries','max_dictionaries','backups'}:
        raise ValueError('Invalid server settings fields')
    for key in ('max_request_bytes', 'max_state_bytes'):
        if type(settings[key]) is not int or settings[key] <= 0:
            raise ValueError('Invalid size limit')
    auto_expand = settings['auto_expand_dictionaries']
    max_dictionaries = settings['max_dictionaries']
    backup_policy = settings['backups']
    if type(auto_expand) is not bool or type(max_dictionaries) is not int or not 1 <= max_dictionaries <= 1024:
        raise ValueError('Invalid scope expansion policy')
    if (not isinstance(backup_policy, dict) or set(backup_policy) != {'enabled','interval_seconds','retention_days','keep_minimum'}
            or type(backup_policy['enabled']) is not bool or any(type(backup_policy[k]) is not int or backup_policy[k] <= 0 for k in ('interval_seconds','retention_days','keep_minimum'))):
        raise ValueError('Invalid backup policy')
    scope_path = (path.parent / settings['scope']).resolve()
    load_scope(scope_path)
    users = settings['users']
    if not isinstance(users,list) or not users or len(set(map(component,users))) != len(users):
        raise ValueError('Invalid users')
    db_path = (path.parent / settings['database']).resolve()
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
            if credentials.authenticate(db, users, token)[0]!=device:raise APIError(401,"Revoked")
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

    def dispatch(environ):
        def reply(status,value):return status,value
        return handle(environ,reply)

    def application(environ,start_response):
        def reply(status, value):
            data = json.dumps(value, ensure_ascii=False).encode()
            statuses = {200: 'OK', 400: 'Bad Request', 401: 'Unauthorized', 403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed', 409: 'Conflict', 411: 'Length Required', 413: 'Content Too Large', 415: 'Unsupported Media Type', 429: 'Too Many Requests', 503: 'Service Unavailable'}
            start_response(f'{status} {statuses[status]}', [(HEADER, __version__), ('Content-Type', 'application/json; charset=utf-8'), ('Content-Length', str(len(data))), ('Cache-Control', 'private, no-store'), ('X-Content-Type-Options', 'nosniff')])
            return [data]
        return reply(*dispatch(environ))

    def handle(environ,reply):
        try:
            route = environ.get('PATH_INFO', '')
            method = environ.get('REQUEST_METHOD', '')
            if route == '/healthz' and method == 'GET':
                with closing(sqlite3.connect(db_path)) as db, db:
                    db.execute("SELECT 1 FROM states LIMIT 1")
                return reply(200, {"status": "ok", **INFO})
            if route.startswith("/rime/") and not compatible(environ.get("HTTP_X_RIME_SYNC_VERSION")):
                return reply(400, {"error":"unsupported_version", **INFO})
            if route == "/rime/v1/version":
                return reply(200, INFO) if method == "GET" else reply(405, {"error":"Use GET"})
            if route == "/rime/v1/devices/register":
                if method != "POST":
                    return reply(405, {"error": "Use POST"})
                auth = environ.get("HTTP_AUTHORIZATION", "")
                with closing(sqlite3.connect(db_path, timeout=20)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    minute = int(time.time() // 60)
                    db.execute(
                        "DELETE FROM registration_limit WHERE minute!=?", (minute,)
                    )
                    db.execute(
                        "INSERT INTO registration_limit VALUES (?,1) ON CONFLICT(minute) DO UPDATE SET attempts=attempts+1",
                        (minute,),
                    )
                    if (
                        db.execute(
                            "SELECT attempts FROM registration_limit"
                        ).fetchone()[0]
                        > 60
                    ):
                        return reply(429, {"error": "Rate limited"})
                    row = db.execute(
                        "SELECT user FROM enrollment WHERE hash=?",
                        (credentials.digest(auth[7:]),),
                    ).fetchone()
                    if not auth.startswith("Bearer ") or not row or row[0] not in users:
                        return reply(401, {"error": "Invalid registration"})
                    identity = {"user": row[0]}
            elif route not in (
                "/rime/v1/state",
                "/rime/v1/token/refresh",
                "/rime/v1/scope/dictionaries",
            ):
                return reply(404, {"error": "Not found"})
            else:
                auth = environ.get("HTTP_AUTHORIZATION", "")
                with closing(sqlite3.connect(db_path, timeout=20)) as db, db:
                    db.execute("BEGIN")
                    identity, auth_kind = credentials.authenticate(
                        db,
                        users,
                        auth[7:] if auth.startswith("Bearer ") else "",
                        refresh=route == "/rime/v1/token/refresh",
                    )
                if identity is None:
                    return reply(401, {"error": "Invalid credentials"})
            if method == 'GET' and route == '/rime/v1/state':
                return reply(200, transact(identity, auth[7:]))
            if method != ('PATCH' if route == '/rime/v1/state' else 'POST'):
                return reply(405, {'error': 'Use GET or PATCH'})
            if environ.get('CONTENT_TYPE', '').split(';')[0] != 'application/json':
                return reply(415, {'error': 'Expected application/json'})
            size = environ.get('CONTENT_LENGTH', '')
            if not size:
                return reply(411, {'error': 'Content-Length required'})
            if not size.isdigit():
                return reply(400, {'error': 'Invalid Content-Length'})
            size = int(size)
            if size > settings['max_request_bytes']:
                return reply(413, {'error': 'Request too large'})
            body = environ['wsgi.input'].read(size)
            if len(body) != size:
                return reply(400, {'error': 'Incomplete body'})
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise APIError(400, 'Expected JSON object')
            if route != "/rime/v1/state":
                with closing(sqlite3.connect(db_path, timeout=20)) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    if route.endswith("/devices/register"):
                        if db.execute(
                            "SELECT user FROM enrollment WHERE hash=?",
                            (credentials.digest(auth[7:]),),
                        ).fetchone() != (identity["user"],):
                            raise APIError(401, "Registration expired")
                        try:
                            return reply(
                                200, credentials.register(db, identity["user"], payload)
                            )
                        except PermissionError:
                            raise APIError(409, "Device conflict or limit")
                    # Revalidate under the mutation lock: another worker may rotate.
                    identity, auth_kind = credentials.authenticate(
                        db, users, auth[7:], refresh=route == "/rime/v1/token/refresh"
                    )
                    if identity is None:raise APIError(401,'Invalid credentials')
                    if route.endswith('/token/refresh'):
                        if set(payload) != {'token'}:raise APIError(400,'Invalid rotation payload')
                        try:result=credentials.rotate(db,identity,auth_kind,payload['token'])
                        except PermissionError:raise APIError(409,'Token rotation conflict')
                    else:
                        scope=load_scope(scope_path)
                        if not auto_expand or not scope['dictionaries']['enabled']:raise APIError(403,'Scope expansion disabled')
                        if set(payload) != {'names'}:raise APIError(400,'Invalid scope payload')
                        result={'names':scopes.extend_scope(db,identity['user'],payload['names'],scope['dictionaries']['names'],max_dictionaries)}
                return reply(200,result)
            return reply(200, transact(identity, auth[7:], payload))
        except APIError as exc:
            return reply(exc.status, {'error': exc.message})
        except (ValueError, TypeError, KeyError):
            return reply(400, {'error': 'Invalid request or snapshot'})
        except (OSError, sqlite3.Error):
            return reply(503, {'error': 'Storage unavailable'})
    return application
