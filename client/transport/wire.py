"""Translate wire errors for sync callers."""

from client.core import protocol
from client.core.protocol import encode
from client.transport.remote_errors import ProtocolError

__all__ = ["decode", "encode"]


def decode(value):
    try:
        return protocol.decode(value)
    except (TypeError, ValueError) as exc:
        raise ProtocolError("Invalid remote text") from exc
