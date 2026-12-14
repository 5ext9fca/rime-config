import json
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from client.core.manifest import PHRASE
from client.core.merge import MergeConflict, merge_file
from client.storage.config_paths import safe_path
from client.storage.filesystem import atomic_write
from client.transport.remote_errors import RemoteError
from client.transport.wire import decode, encode


@dataclass
class PhraseChange:
    target: Path
    device: str
    files: list
    base: dict
    local: dict
    merged: dict
    updates: dict

    def recheck(self):
        if self.files and read_phrase(self.target, self.device) != self.local[PHRASE]:
            raise RemoteError("同步期间实际短语已变化，保留本地修改并在下一轮重新合并")

    @contextmanager
    def apply(self, state):
        target, files = self.target, self.files
        local, merged = self.local, self.merged
        self.recheck()
        session = state / "backups" / uuid.uuid4().hex
        changes = [name for name in files if merged[name] != local[name]]
        for name in changes:
            if local[name] is not None:
                atomic_write(safe_path(session, name), decode(local[name]))
        completed = []
        try:
            for name in changes:
                path = safe_path(target, name)
                self.recheck()
                if merged[name] is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, decode(merged[name]))
                completed.append(name)
            yield session, changes
        except BaseException:
            for name in reversed(completed):
                path = safe_path(target, name)
                if read_phrase(self.target, self.device) != merged[name]:
                    continue
                if local[name] is None:
                    path.unlink(missing_ok=True)
                else:
                    atomic_write(path, decode(local[name]))
            raise


def read_phrase(target, device):
    from client.config.identity import installation_id

    safe_path(target)
    marker = target / "installation.yaml"
    from client.storage.filesystem import is_link

    if is_link(marker) or not marker.is_file() or installation_id(target) != device:
        raise RemoteError("实际 Rime 目录的安装身份不一致，暂停同步")
    path = safe_path(target, PHRASE)
    try:
        return encode(path.read_bytes())
    except FileNotFoundError:
        if installation_id(target) != device:
            raise RemoteError("实际 Rime 目录已失效")
        return None


def compare(target, device, files, baseline, pending, remote, state, resolve):
    local, merged, updates, conflicts = {}, {}, {}, {}
    base = {k: v for k, v in baseline.get("configuration", {}).items() if k == PHRASE}
    for name in files:
        local[name] = read_phrase(target, device)
        server_value = remote["configuration"].get(name)
        if server_value is not None:
            decode(server_value)
        if (
            name in base
            and base[name] is not None
            and name not in remote["configuration"]
        ):
            raise RemoteError("服务端缺少已同步文件且没有删除标记，拒绝推断删除")
        try:
            if (
                name not in base
                and name in remote["configuration"]
                and server_value is None
                and local[name] is not None
            ):
                raise RemoteError("远端删除标记与本地文件冲突")
            pending_configs = pending.get("configuration", {})
            known_upload = (
                name in pending_configs and pending_configs[name] == server_value
            )
            merge_base = server_value if known_upload else base.get(name)
            merged[name] = merge_file(
                merge_base, local[name], server_value, name in base or known_upload
            )
        except (RemoteError, MergeConflict):
            conflicts[name] = {
                "base": base.get(name),
                "local": local[name],
                "remote": server_value,
            }
            if resolve in ("local", "remote"):
                merged[name] = local[name] if resolve == "local" else server_value
            else:
                continue
        if merged[name] != server_value:
            updates[name] = merged[name]
    if conflicts:
        conflict_path = safe_path(state, "conflicts.json")
        atomic_write(
            conflict_path,
            json.dumps(
                {"revision": remote["revision"], "files": conflicts}, indent=2
            ).encode(),
        )
        if resolve not in ("local", "remote"):
            raise RemoteError(
                f"短语冲突，双方 Base64 内容已保留: {conflict_path}；检查后使用 rime-sync sync --resolve local 或 remote"
            )
        print(f"按显式选择解决 {len(conflicts)} 个短语冲突: {resolve}", flush=True)
    return PhraseChange(target, device, files, base, local, merged, updates)
