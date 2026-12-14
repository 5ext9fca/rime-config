from client.storage.config_paths import safe_path
from client.transport.remote_errors import RemoteError


def require_installation(target, device):
    from client.config.identity import installation_id

    safe_path(target)
    marker = target / "installation.yaml"
    from client.storage.filesystem import is_link

    if is_link(marker) or not marker.is_file() or installation_id(target) != device:
        raise RemoteError("实际 Rime 目录的安装身份不一致，暂停同步")
