"""Compatibility for callers of the original repository."""
from server.storage.repository import read, write

__all__ = ["read", "write"]
