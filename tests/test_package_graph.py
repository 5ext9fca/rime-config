"""Check package cycles including local imports and compatibility edges."""

import ast
import unittest
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHIMS = {
    "client.core.scope",
    "client.services.service",
    "client.platforms.windows.windows_security",
    "client.platforms.linux.wayland_idle",
    "server.sync.repository",
    "server.storage.migration",
}


def imports(path, name):
    package = name if path.stem == "__init__" else name.rpartition(".")[0]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            yield source
            yield from (source + "." + alias.name for alias in node.names)


class PackageGraph(unittest.TestCase):
    def test_dependency_direction(self):
        modules = {
            ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(
                ".__init__"
            ): p
            for folder in ("client", "server")
            for p in (ROOT / folder).rglob("*.py")
        }
        graph = {}
        for name, path in modules.items():
            deps = modules.keys() & set(imports(path, name))
            self.assertFalse(deps & SHIMS, (name, deps & SHIMS))
            if name in SHIMS:
                continue
            source = ".".join(name.split(".")[:2])
            for dep in deps:
                dest = ".".join(dep.split(".")[:2])
                if source == dest:
                    continue
                if (name, dep) == (
                    "client.platforms.windows.windows_runner",
                    "client.cli",
                ):
                    continue
                if source == "server.storage":
                    self.assertNotIn(
                        dest,
                        {
                            "server.sync",
                            "server.backup",
                            "server.management",
                            "server.api",
                        },
                    )
                if source.startswith("client."):
                    self.assertFalse(dest.startswith("server."), name)
                graph.setdefault(source, set()).add(dest)
        tuple(TopologicalSorter(graph).static_order())
