import hashlib

from client.core.dictionary_format import component, validate_snapshot
from client.storage.filesystem import atomic_write
from client.storage.snapshots import checked, snapshots
from client.transport.remote_errors import RemoteError
from client.transport.wire import decode, encode


def confirm_snapshot(name, data, current, base, pending, revision):
    """Only remember a GET that matches an independently known snapshot."""
    previous = pending.get("confirmed_dictionaries", {}).get(name, {})
    digest = hashlib.sha256(data).hexdigest()
    candidate = pending.get("dictionaries", {}).get(name)
    value = encode(data)
    if current is None and candidate is not None and candidate != value:
        raise RemoteError(
            f"词典 {name} 本地快照缺失，待上传内容与远端不同，请核对备份后恢复"
        )
    if (
        current is not None
        and current != data
        and value not in (base, candidate)
        and not (
            previous.get("sha256") == digest and 0 <= previous["revision"] <= revision
        )
    ):
        raise RemoteError(
            f"词典 {name} 快照分叉，远端内容未知，保留双方；请核对设备 ID 和原生同步前备份"
        )
    return {"sha256": digest, "revision": revision}


def receive(remote, device, names, sync_dir, store, baseline, pending):
    own_before = snapshots(sync_dir, [device], names) if names else {}
    own_base = baseline.get("dictionaries", {})

    confirmed = dict(pending.get("confirmed_dictionaries", {}))

    for owner, dictionaries in remote["dictionaries"].items():
        component(owner)
        for name, value in dictionaries.items():
            if name not in names:
                continue
            data = decode(value)
            validate_snapshot(data, owner, name)
            if owner == device:
                path_key = f"{device}/{name}.userdb.txt"
                current = own_before.get(path_key)
                proof = confirm_snapshot(
                    name, data, current, own_base.get(name), pending, remote["revision"]
                )
                if value != own_base.get(name):
                    confirmed[name] = proof
                else:
                    confirmed.pop(name, None)
                if current is None:
                    # Restore a lost local snapshot without touching a live database.
                    atomic_write(checked(sync_dir / path_key), data)
            else:
                atomic_write(store / owner / (name + ".userdb.txt"), data)
    return confirmed
