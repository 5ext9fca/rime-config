"""Authenticated HTTPS transport and endpoint configuration."""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from client.config.remote import load_remote, validate_remote
from client.core import protocol
from client.transport.remote_errors import (
    AuthenticationError,
    ProtocolError,
    RateLimitError,
    RegistrationConflict,
    RemoteError,
    RevisionChanged,
    RotationConflict,
    ScopeError,
    ServiceUnavailable,
    SizeLimitError,
    VersionError,
)
from client.version import HEADER, __version__, compatible

__all__ = [
    "NoRedirect",
    "Path",
    "VersionError",
    "check_version",
    "http_error",
    "load_remote",
    "probe",
    "request",
    "validate_remote",
]


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def http_error(code, method, path):
    if code == 409:
        if (method, path) == ("PATCH", protocol.STATE):
            return RevisionChanged("服务端版本变化，下一轮重新拉取合并")
        if (method, path) == ("POST", protocol.REGISTER):
            return RegistrationConflict("设备 ID 已占用或超出注册限制")
        if (method, path) == ("POST", protocol.REFRESH):
            return RotationConflict("设备令牌轮换冲突，保留待确认令牌")
    error = {
        401: AuthenticationError,
        403: ScopeError,
        413: SizeLimitError,
        429: RateLimitError,
        503: ServiceUnavailable,
    }.get(code, ProtocolError)
    return error(f"服务端返回 HTTP {code}")


def check_version(headers):
    if not headers or not compatible(headers.get(HEADER)):
        raise VersionError(f"客户端 {__version__} 与服务端版本不兼容，请升级两端")


def probe(config):
    url = urllib.parse.urljoin(config["url"], protocol.VERSION)
    req = urllib.request.Request(url, headers={HEADER: __version__})
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            req, timeout=config["timeout_seconds"]
        ) as response:
            check_version(response.headers)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code in (400, 404):
            raise VersionError("服务端不支持当前版本，请升级两端") from exc
        raise http_error(exc.code, "GET", protocol.VERSION) from exc
    except (OSError, http.client.HTTPException) as exc:
        raise RemoteError("版本检查失败，请检查网络") from exc


def request(config, method, payload=None):
    token = config.get("token", "")
    if (
        len(token) < 32
        or not token.isascii()
        or any(ord(c) < 33 or ord(c) > 126 for c in token)
    ):
        raise RemoteError("同步令牌未配置或无效，请先运行 rime-sync init")
    if method != "GET":
        probe(config)
    body = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        config["url"],
        data=body,
        method=method,
        headers={
            HEADER: __version__,
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.build_opener(NoRedirect()).open(
            req, timeout=config["timeout_seconds"]
        ) as response:
            check_version(response.headers)
            raw = response.read(80 * 1024 * 1024 + 1)
            if len(raw) > 80 * 1024 * 1024:
                raise SizeLimitError("响应过大")
            if response.status != 200:
                raise ProtocolError("Invalid server response")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code < 500:
            check_version(exc.headers)
        raise http_error(
            exc.code, method, urllib.parse.urlsplit(config["url"]).path
        ) from exc
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("服务端响应格式错误") from exc
    except (OSError, http.client.HTTPException) as exc:
        raise RemoteError("HTTPS 同步失败，请检查网络、证书与服务状态") from exc
