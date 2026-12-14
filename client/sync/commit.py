"""Persist candidates before sending and verify the server receipt."""

import json

from client.storage.filesystem import atomic_write
from client.sync.journal import check_revision
from client.transport.remote_errors import RemoteError


def commit(api, remote, baseline, pending_path, journal, phrase, exported):
    device = remote["device"]
    remote_own = remote["dictionaries"].get(device, {})
    updates = phrase.updates
    candidates = journal["dictionaries"]
    dictionary_updates = {
        name: value for name, value in exported.items() if remote_own.get(name) != value
    }
    if updates or dictionary_updates:
        phrase.recheck()
        candidates.update(dictionary_updates)
        journal["configuration"].update(updates)
        atomic_write(pending_path, json.dumps(journal, indent=2).encode())
        acknowledged = api.patch_state(remote["revision"], updates, dictionary_updates)
        confirmed_files = acknowledged["configuration"]
        if any(
            key not in confirmed_files or confirmed_files[key] != value
            for key, value in updates.items()
        ):
            raise RemoteError("服务端未确认短语提交，保留待确认状态")
        check_revision(acknowledged, baseline, journal)
        if (
            acknowledged["user"] != remote["user"]
            or acknowledged["device"] != device
            or any(
                acknowledged["dictionaries"].get(device, {}).get(k) != v
                for k, v in dictionary_updates.items()
            )
        ):
            raise RemoteError("服务端未确认本设备词典提交，保留待确认状态")
    else:
        acknowledged = remote
    return acknowledged
