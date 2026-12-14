"""Operation-specific client for the v1 API."""

from urllib.parse import urljoin

from client.core import protocol
from client.transport import http_transport
from client.transport.remote_errors import ProtocolError


class RemoteClient:
    def __init__(self, config, transport=None):
        self.config = config
        self.send = http_transport.request if transport is None else transport

    def probe_version(self):
        return http_transport.probe(self.config)

    def _post(self, path, payload):
        return self.send(
            dict(self.config, url=urljoin(self.config["url"], path)), "POST", payload
        )

    def register(self, device, token):
        result = self._post(protocol.REGISTER, {"device": device, "token": token})
        if (
            not isinstance(result, dict)
            or result.get("status") != "registered"
            or result.get("device") != device
            or not isinstance(result.get("user"), str)
            or not result["user"]
        ):
            raise ProtocolError("注册凭据无效")
        return result

    def refresh_token(self, token):
        if self._post(protocol.REFRESH, {"token": token}) != {"status": "rotated"}:
            raise ProtocolError("令牌轮换回执无效")

    def expand_dictionaries(self, names):
        # The subsequent GET is authoritative.
        return self._post(protocol.EXPAND, {"names": names})

    @staticmethod
    def _state(result):
        try:
            return protocol.validate_state(result)
        except (KeyError, TypeError, ValueError) as exc:
            raise ProtocolError("服务端状态格式或范围无效") from exc

    def get_state(self):
        return self._state(self.send(self.config, "GET"))

    def patch_state(self, revision, configuration, dictionaries):
        payload = {
            "base_revision": revision,
            "configuration": configuration,
            "dictionaries": dictionaries,
        }
        return self._state(self.send(self.config, "PATCH", payload))
