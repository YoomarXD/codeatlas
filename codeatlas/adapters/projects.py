"""Shows another project of yours as one box at the edge when this one refers to it."""

import ast
import posixpath
import re
from pathlib import Path

from .. import changes, layers
from ..layers import Adapter
from ..roles import classify
from ..store import history, load, projects

HOME = str(Path.home())
# A path in code or config. Each candidate is then checked against the real project folders.
PART = r"""/[^\s"'`:;,(){}<>\[\]$*|]+"""
PATHS = re.compile(
    rf"(?:~|\$HOME|\$\{{HOME\}}|\.\.)(?:{PART})+|(?<![\w.~}}/])(?:{PART}){{2,}}"
)
CONFIG = (
    ".yml",
    ".yaml",
    ".toml",
    ".json",
    ".service",
    ".conf",
    ".cfg",
    ".ini",
    ".sh",
    ".desktop",
)
GENERIC = {
    "app",
    "src",
    "tests",
    "test",
    "scripts",
    "tools",
    "lib",
    "utils",
    "docs",
    "config",
    "core",
    "server",
}


def paths(path, text):
    return [
        (i, found)
        for i, line in enumerate(text.splitlines(), 1)
        if "/" in line and len(line) < 4000
        for found in PATHS.findall(line)
    ]


def imports(path, text):
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    found = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            found += [(n.lineno, a.name) for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            found.append((n.lineno, n.module))
    return found


def packages(name, root):
    """Python packages at the top of a project, which is what another project would import."""
    snap = load(name) or {"nodes": []}
    tops = {n["path"].split("/")[0] for n in snap["nodes"] if "/" in n["path"]}
    return {t for t in tops - GENERIC if (root / t / "__init__.py").is_file()}


class Projects(Adapter):
    name = "projects"
    title = "Other projects"
    about = "Your other projects that this one refers to, by path or by import"
    files = ("*.service",)

    def map(self, place):
        root = place.root
        # Code inside a nested project is already part of the outer project's own map.
        others = {
            name: other
            for name, other in place.registry.items()
            if name != place.project
            and other != root
            and not other.is_relative_to(root)
        }
        nodes, edges = {}, {}

        def link(who, name, inside=""):
            box = f"@project/{name}"
            nodes[box] = {
                "id": box,
                "kind": "project",
                "name": name,
                "side": True,
                "opens": True,
                "project": name,
                "caption": "Your project",
                "facts": [["Folder", layers.home_of(others[name])]],
            }
            edges[who, f"{box}/{inside}" if inside else box] = "refers to"

        def locate(found, near):
            if found.startswith(".."):
                options = [(root / near).parent / found, root / found]
            else:
                options = [Path(re.sub(r"^(~|\$HOME|\$\{HOME\})", HOME, found))]
            for option in options:
                target = Path(posixpath.normpath(option))
                homes = [n for n, r in others.items() if target.is_relative_to(r)]
                if homes and not target.is_relative_to(root):
                    name = max(homes, key=lambda n: len(str(others[n])))
                    inside = str(target.relative_to(others[name]))
                    exists = (others[name] / inside).is_file()
                    return name, inside if exists else ""
            return None

        files = place.code + [p for p in place.files if p.endswith(CONFIG)]
        for path, found in place.each(files, paths):
            for line, text in found:
                hit = locate(text.rstrip("."), path)
                if hit:
                    link(place.owner(path, line), *hit)
        owners = {}
        for name, other in others.items():
            for top in packages(name, other):
                owners[top] = None if top in owners else name
        mine = {p.split("/")[0].removesuffix(".py") for p in place.code}
        python = [p for p in place.code if p.endswith(".py")]
        for path, found in place.each(python, imports) if owners else ():
            for line, module in found:
                name = owners.get(module.split(".")[0])
                if name and module.split(".")[0] not in mine:
                    inside = module.replace(".", "/") + ".py"
                    link(
                        place.owner(path, line),
                        name,
                        inside if (others[name] / inside).is_file() else "",
                    )
        return list(nodes.values()), [[a, b, what] for (a, b), what in edges.items()]

    def live(self, project, nodes):
        return {n["id"]: {"stamp": self.version(n["project"])} for n in nodes}

    def version(self, name):
        rows = history(name)
        return rows[0][0] if rows else None

    def inside(self, project, node):
        name, box = node["project"], node["id"]
        snap = load(name) if name in projects() else None
        if not snap:
            return None
        called, calling = {b for _, b in snap["edges"]}, {a for a, _ in snap["edges"]}
        nodes = []
        for n in snap["nodes"]:
            shape, icon = classify(n, n["id"] in called, n["id"] in calling)
            nodes.append(
                {
                    k: n[k]
                    for k in ("name", "line", "end", "technique", "complexity", "test")
                }
                | {
                    "id": f"{box}/{n['id']}",
                    "path": f"{box}/{n['path']}",
                    "shape": shape,
                    "icon": icon,
                }
            )
        return {
            "nodes": nodes,
            "edges": [[f"{box}/{a}", f"{box}/{b}"] for a, b in snap["edges"]],
            "stamp": snap["id"],
        }

    def source(self, project, node, at):
        name = node["project"]
        snap, inner = load(name), at.removeprefix(node["id"] + "/")
        found = next((n for n in snap["nodes"] if n["id"] == inner), None)
        if not found:
            return None, "This function is no longer there", None
        return *changes.body(projects()[name], snap["rev"], found), None


ADAPTER = Projects()
