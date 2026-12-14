"""Compatibility imports for the shared server scope API."""
from client.config.manifest import load_scope
from client.core.manifest import PHRASE, phrase_files

__all__ = ["load_scope", "PHRASE", "phrase_files"]
