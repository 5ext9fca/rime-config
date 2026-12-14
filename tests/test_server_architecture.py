import ast
import unittest
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path


class ServerDependencies(unittest.TestCase):
    def test_boundaries(self):
        root = Path(__file__).resolve().parents[1]
        paths = {
            ".".join(p.relative_to(root).with_suffix("").parts).removesuffix(
                ".__init__"
            ): p
            for p in (root / "server").rglob("*.py")
        }
        allowed = {
            "client.version",
            "client.core.protocol",
            "client.core.manifest",
            "client.config.manifest",
            "client.core.dictionary_format",
            "client.config.identity",
            "client.storage.config_paths",
            "client.storage.file_lock",
            "client.storage.filesystem",
            "client.maintenance.logs",
        }
        graph = {}
        for name, path in paths.items():
            package = name if path.stem == "__init__" else name.rpartition(".")[0]
            deps = set()
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    modules = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    source = resolve_name(
                        "." * node.level + (node.module or ""), package
                    )
                    modules = [source + "." + a.name for a in node.names]
                    if not source.startswith("client"):
                        modules.append(source)
                else:
                    continue
                for module in modules:
                    if module.split(".")[0] == "client":
                        self.assertEqual(name, "server.shared")
                        self.assertTrue(
                            module in allowed or module.rpartition(".")[0] in allowed,
                            module,
                        )
                    if module in paths:
                        deps.add(module)
            if name != "server.storage.migration" and name.startswith(
                (
                    "server.sync.",
                    "server.identity.",
                    "server.storage.",
                    "server.backup.",
                )
            ):
                self.assertFalse(
                    any(
                        d.startswith(
                            (
                                "server.app",
                                "server.api",
                                "server.management",
                                "server.__main__",
                            )
                        )
                        for d in deps
                    ),
                    name,
                )
            graph[name] = deps
        tuple(TopologicalSorter(graph).static_order())
