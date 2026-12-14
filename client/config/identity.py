"""Initialize and load a private, project-local device identity."""

import getpass
import json
import os
from pathlib import Path
import re
import sys

from client.core.dictionary_format import component
from client.storage.filesystem import atomic_write
from client.storage.config_paths import safe_path


def valid_token(token):
    if (
        not isinstance(token, str)
        or len(token) < 32
        or not token.isascii()
        or not all(33 <= ord(c) <= 126 for c in token)
        or token.startswith("REPLACE_")
    ):
        raise ValueError("令牌至少需要 32 个可打印 ASCII 字符，不能使用占位符")
    return token


def load_identity(path):
    path = Path(os.path.abspath(Path(path).expanduser()))
    safe_path(path.parent, path.name)
    if not path.exists():
        return {}
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or set(value) != {
        "version",
        "installation_id",
        "token",
        "target",
    }:
        raise ValueError(
            "设备配置字段须为 version、installation_id、token、target；可使用 rime-sync init 初始化"
        )
    if type(value["version"]) is not int or value["version"] != 1:
        raise ValueError("设备配置要求 version=1")
    if not isinstance(value["installation_id"], str):
        raise ValueError("installation_id 必须是字符串")
    component(value["installation_id"])
    valid_token(value["token"])
    if not isinstance(value["target"], str) or not Path(value["target"]).is_absolute():
        raise ValueError("设备配置 target 必须为绝对路径")
    return value


def installation_id(target):
    path = Path(target) / "installation.yaml"
    if not path.exists():
        return None
    # Rime writes a simple top-level scalar. Avoid parsing unrelated YAML fields.
    matches = [
        line
        for line in path.read_text(encoding="utf-8-sig").splitlines()
        if line.startswith("installation_id:")
    ]
    if len(matches) != 1:
        raise ValueError("installation.yaml 的 installation_id 缺失或重复")
    match = re.fullmatch(
        r"""installation_id:[ \t]*(?:"([^"\\]*)"|'([^']*)'|([A-Za-z0-9_.-]+))[ \t]*(?:#.*)?""",
        matches[0],
    )
    if not match:
        raise ValueError("无法读取 installation_id；请使用 Rime 生成的普通字符串格式")
    value = next(v for v in match.groups() if v is not None)
    component(value)
    return value


def initialize(
    path, target, device_id=None, token_stdin=False, *, remote_path, server_url=None
):
    import secrets
    from client.project import DEFAULTS
    from client.storage.file_lock import lock_exclusive
    from client.transport.http_transport import VersionError, load_remote, request, validate_remote
    from client.transport.remote_errors import RemoteError, RevisionChanged

    path = Path(path).expanduser().absolute()
    remote = Path(remote_path).expanduser().absolute()
    target = Path(target).absolute()
    device = installation_id(target)
    if not device or (device_id and device != device_id):
        raise ValueError("请确认 Rime 安装 ID")
    pending = path.with_name(path.name + ".pending.local.json")
    lock = path.with_name(path.name + ".lock.local.json")
    files = [path, remote, pending, lock]
    if len({str(f.resolve()).casefold() for f in files}) != 4:
        raise ValueError("私有文件路径冲突")
    for f in files:
        safe_path(f.parent, f.name)
        if target in f.resolve().parents:
            raise ValueError("私有文件不能放入 Rime 目录")
    config = load_remote(remote if remote.exists() else DEFAULTS / "remote.json.example")
    default = config["url"] if "YOUR_PUBLIC_HOST" not in config["url"] else ""
    if not server_url and not token_stdin and sys.stdin.isatty():
        server_url = input(f"HTTPS 服务端地址 [{default}]: ").strip()
    url = (server_url or default).rstrip("/")
    if not url:
        raise ValueError("请提供 --server-url")
    if not url.endswith("/rime/v1/state"):
        url += "/rime/v1/state"
    config.update(url=url, enabled=True)
    validate_remote(config)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with lock.open("a") as stream:
        lock_exclusive(stream)
        old = load_identity(path)
        binding = [url, device, str(target)]
        saved = json.loads(pending.read_text()) if pending.exists() else {}
        if saved and saved["binding"] != binding:
            raise ValueError("有其他待确认注册")
        try:
            if old:
                if (
                    (default != url and not (saved and saved["token"] == old["token"]))
                    or old["installation_id"] != device
                    or old["target"] != str(target)
                ):
                    raise ValueError("已有设备绑定不同，请核对身份")
                result = request(dict(config, token=old["token"]), "GET")
                value = old
            else:
                candidate = (
                    valid_token(saved["token"]) if saved else secrets.token_urlsafe(48)
                )
                if not token_stdin and not sys.stdin.isatty():
                    raise ValueError("请用 --token-stdin")
                secret = valid_token(
                    sys.stdin.readline(8193).rstrip("\r\n")
                    if token_stdin
                    else getpass.getpass("统一注册令牌: ")
                )
                atomic_write(
                    pending, json.dumps(dict(binding=binding, token=candidate)).encode()
                )
                result = request(
                    dict(
                        config,
                        url=url.removesuffix("/state") + "/devices/register",
                        token=secret,
                    ),
                    "POST",
                    dict(device=device, token=candidate),
                )
                if not isinstance(result, dict) or result.get("status") != "registered":
                    raise ValueError("注册凭据无效")
                value = dict(
                    version=1,
                    installation_id=device,
                    token=candidate,
                    target=str(target),
                )
            if (
                not isinstance(result, dict)
                or result.get("device") != device
                or not result.get("user")
            ):
                raise ValueError("服务端设备不匹配")
        except VersionError as exc:
            raise ValueError(str(exc)) from exc
        except RevisionChanged as exc:
            raise ValueError("设备 ID 已占用或超出注册限制") from exc
        except RemoteError as exc:
            raise ValueError("注册或验证失败，请核对地址和凭据并重试") from exc
        if not old:
            atomic_write(path, json.dumps(value, indent=2).encode())
        atomic_write(remote, json.dumps(config, indent=2).encode())
        pending.unlink(missing_ok=True)
        print("设备身份已确认，云同步已启用。")
        return value
