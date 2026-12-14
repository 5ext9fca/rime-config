"""One locked round of personal data synchronization."""

import json
import tempfile
from pathlib import Path

from client.storage.filesystem import atomic_write
from client.sync.authorization import fetch_authorized
from client.sync.binding import require_installation
from client.sync.commit import commit
from client.sync.exchange import exchange
from client.sync.journal import finish, load, save_baseline
from client.sync.phrase import compare, read_phrase
from client.sync.snapshots import receive
from client.transport.api import RemoteClient
from client.transport.wire import encode


def run_round(
    api: RemoteClient,
    target,
    sync_dir,
    device,
    state,
    *,
    files,
    names,
    rotate,
    resolve,
    native,
):
    binding = [api.config["url"], device, str(target), str(sync_dir)]
    baseline_path, baseline, pending_path, pending = load(state, binding)
    if not files:
        require_installation(target, device)
    else:
        read_phrase(target, device)
    if rotate:
        rotate()
    remote = fetch_authorized(api, device, names, files, baseline, pending)
    phrase = compare(target, device, files, baseline, pending, remote, state, resolve)
    own_base = baseline.get("dictionaries", {})
    candidates = dict(pending.get("dictionaries", {}))
    # All config conflicts are detected before native commands or uploads.
    with tempfile.TemporaryDirectory(prefix="incoming-", dir=state) as temp:
        store = Path(temp)
        require_installation(target, device)
        confirmed = receive(remote, device, names, sync_dir, store, baseline, pending)
        # Native export may replace the only local copy of a confirmed
        # intermediate version. Keep its proof across subsequent PATCHes.
        journal = {
            "binding": binding,
            "user": remote["user"],
            "base_revision": remote["revision"],
            "configuration": pending.get("configuration", {}),
            "dictionaries": candidates,
            "confirmed_dictionaries": confirmed,
        }
        if confirmed and journal != pending:
            atomic_write(pending_path, json.dumps(journal, indent=2).encode())
        if names:
            outcome, outgoing = exchange(
                sync_dir,
                store,
                device,
                state / "dictionary-apply",
                names=names,
                native=native,
                native_state=state.parent / "native-all",
                return_outcome=True,
            )
        else:
            outgoing = {}
    exported = {
        Path(path).name.removesuffix(".userdb.txt"): encode(data)
        for path, data in outgoing.items()
    }
    require_installation(target, device)
    acknowledged = commit(
        api,
        remote,
        baseline,
        pending_path,
        journal,
        phrase,
        exported,
    )
    with phrase.apply(state) as (session, changes):
        application = (
            outcome.application if names else {"mode": "snapshots-only", "names": []}
        )
        save_baseline(
            baseline_path,
            binding,
            acknowledged,
            phrase,
            changes,
            {**own_base, **exported},
            names,
            application,
        )
    finish(pending_path, journal, outgoing, files)
    return session, acknowledged["revision"]
