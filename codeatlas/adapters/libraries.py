"""Keeps every third-party codebase in one closed box at the edge, apart from your own code.

A box opens to the parts your code uses. If the source is on this computer, it can show all of it.
To point at a source that is somewhere else:

python -m codeatlas.adapters.libraries odoo /path/to/odoo
"""

import ast
import builtins
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

from ..layers import Adapter, drawn, home_of, keep_inside, tell
from ..store import SKIP, configure, settings
from ..structure import LANG, connect, digest, parse

NODE = {
    "assert",
    "async_hooks",
    "buffer",
    "child_process",
    "cluster",
    "console",
    "constants",
    "crypto",
    "dgram",
    "diagnostics_channel",
    "dns",
    "domain",
    "events",
    "fs",
    "http",
    "http2",
    "https",
    "inspector",
    "module",
    "net",
    "os",
    "path",
    "perf_hooks",
    "process",
    "punycode",
    "querystring",
    "readline",
    "repl",
    "stream",
    "string_decoder",
    "timers",
    "tls",
    "trace_events",
    "tty",
    "url",
    "util",
    "v8",
    "vm",
    "wasi",
    "worker_threads",
    "zlib",
}
# Standard modules that newer Pythons dropped, and the ones that only Python 2 had.
OLD = """
BaseHTTPServer Bastion CGIHTTPServer ConfigParser Cookie DocXMLRPCServer MimeWriter Queue
SimpleHTTPServer SimpleXMLRPCServer SocketServer StringIO Tix Tkinter UserDict UserList UserString
_abcoll _bootlocale _dummy_thread _dummy_threading _winapi _winreg aifc anydbm asynchat asyncore
audioop binhex bsddb cPickle cProfile cStringIO cgi cgitb chunk commands compiler cookielib copy_reg
crypt dbhash dircache distutils dl dumbdbm dummy_threading exceptions formatter fpformat
future_builtins gdbm hotshot htmlentitydefs htmllib httplib ihooks imghdr imp imputil java lib2to3
macpath macurl2path mailcap md5 mhlib mimetools mimify msilib msvcrt multifile mutex new nis nntplib
nt ntpath org ossaudiodev parser pipes popen2 posixfile repr rexec rfc822 robotparser sets sgmllib
sha smtpd sndhdr spwd statvfs stringold strop sunau sunaudio symbol telnetlib thread tkColorChooser
tkCommonDialog tkFileDialog tkFont tkMessageBox tkSimpleDialog toaiff ttk urllib2 urlparse user uu
whichdb winreg xdrlib xmllib xmlrpclib
"""
STANDARD = (
    set(OLD.split())
    | sys.stdlib_module_names
    | {"__main__", "__builtin__", "_typeshed"}
)
JS = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx")
FROM = re.compile(
    r"""\bimport\s+(?:type\s+)?([\w$*{}\s,]+?)\s+from\s*["']([^"'\n]+)["']"""
)
REQUIRE = re.compile(
    r"""\b(?:const|let|var)\s+([\w$]+|\{[^}]*\})\s*=\s*(?:await\s+)?(?:require|import)\(\s*["']([^"'\n]+)["']"""
)
ALONE = re.compile(r"""^\s*import\s*["']([^"'\n]+)["']""", re.MULTILINE)
GO = re.compile(
    r'^\s*(?:import\s+)?(?:([\w.]+)\s+)?"([\w.-]+\.\w+/[^"]+)"', re.MULTILINE
)
MOST_FILES = 6000


def python_uses(path, text):
    """Each use of an imported name, as (line, module, what)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        return []
    names, found = {}, []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                names[a.asname or a.name.split(".")[0]] = (
                    a.name if a.asname else a.name.split(".")[0],
                    "",
                )
                found.append((n.lineno, a.name, ""))
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            for a in n.names:
                names[a.asname or a.name] = (n.module, a.name)
                found.append((n.lineno, n.module, ""))

    def visit(n):
        chain, at = [], n
        while isinstance(at, ast.Attribute):
            chain.append(at.attr)
            at = at.value
        if isinstance(at, ast.Name) and at.id in names:
            module, name = names[at.id]
            parts = [name, *reversed(chain)] if name else chain[::-1]
            found.append((n.lineno, module, ".".join(parts[:2])))
            return
        for child in ast.iter_child_nodes(n):
            visit(child)

    for n in tree.body:
        visit(n)
    return found


def js_uses(path, text):
    names, found = {}, []

    def line(at):
        return text.count("\n", 0, at) + 1

    for test in (FROM, REQUIRE):
        for m in test.finditer(text):
            what, module = m.groups()
            found.append((line(m.start()), module, ""))
            inner = re.search(r"\{([^}]*)\}", what)
            for part in inner[1].split(",") if inner else ():
                pair = re.split(r"\s+as\s+|\s*:\s*", part.strip().removeprefix("type "))
                if pair[0]:
                    names[pair[-1]] = (module, pair[0])
            whole = re.match(
                r"\s*(?:\*\s+as\s+)?([\w$]+)", re.sub(r"\{[^}]*\}", "", what)
            )
            if whole:
                names[whole[1]] = (module, None)
    found += [(line(m.start()), m[1], "") for m in ALONE.finditer(text)]
    if names:
        each = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        for i, row in enumerate(text.splitlines(), 1):
            if re.match(r"\s*(import\b|//|\*)|.*\brequire\(", row):
                continue
            for name, member in re.findall(
                rf"(?<![\w$.\"'/-])({each})\b(?:\??\.([\w$]+))?", row
            ):
                module, real = names[name]
                parts = [real or (name if not member else ""), member]
                found.append((i, module, ".".join(p for p in parts if p)))
    return found


def go_uses(path, text):
    found, names = [], {}
    for m in GO.finditer(text):
        names[m[1] or re.sub(r"^go-|/v\d+$", "", m[2]).rsplit("/", 1)[-1]] = m[2]
        found.append((text.count("\n", 0, m.start()) + 1, m[2], ""))
    for i, row in enumerate(text.splitlines(), 1):
        for name, member in re.findall(r"\b(\w+)\.([A-Z]\w*)", row):
            if name in names:
                found.append((i, names[name], member))
    return found


def other_uses(path, text):
    """C# namespaces and Rust crates. Only the imports are known, not which call uses which."""
    if path.endswith(".cs"):
        test = (
            r"^\s*(?:global )?using (?:static )?(?:\w+ = )?((?!System\b)[A-Z][\w.]*);"
        )
    elif path.endswith(".rs"):
        test = r"^\s*(?:pub )?use ((?!std\b|core\b|alloc\b|crate\b|self\b|super\b)[a-z]\w*)::"
    else:
        return []
    return [
        (text.count("\n", 0, m.start(1)) + 1, m[1], "")
        for m in re.finditer(test, text, re.MULTILINE)
    ]


def uses(path, text):
    if path.endswith(".py"):
        return python_uses(path, text)
    if path.endswith(JS):
        return js_uses(path, text)
    return go_uses(path, text) if path.endswith(".go") else other_uses(path, text)


class Own:
    """Tells this project's modules from everyone else's."""

    def __init__(self, place):
        self.folders, self.homes, self.importable = set(), defaultdict(set), set()
        for p in place.code:
            parts = p.rsplit(".", 1)[0].split("/")
            self.folders.update(parts[:-1])
            if p.endswith(".py"):
                # Where each module or package could be imported from.
                for i in range(len(parts)):
                    self.homes[parts[i]].add("/".join(parts[:i]))
                self.importable |= {"/".join(parts), "/".join(parts[:-1])}
        self.odoo = any(p.endswith("/__manifest__.py") for p in place.code)
        text = "\n".join(place.text(p) for p in place.code if p.endswith(".cs"))
        self.spaces = set(re.findall(r"\bnamespace ([\w.]+)", text))
        self.go = re.findall(
            r"^module (\S+)",
            "\n".join(place.text(p) for p in place.files if p.endswith("go.mod")),
            re.MULTILINE,
        )

    def nearby(self, top, path, module):
        """Whether a Python import can mean a file of this project.

        A module far away in another part of the project does not count: storefront/services/odoo.py
        is not what an add-on imports as odoo.
        """
        for home in self.homes.get(top, ()):
            inside = f"{home}/{top}" if home else top
            if module != top:
                if inside not in self.homes.get(module.split(".")[1], ()):
                    continue
            elif inside not in self.importable:
                # A folder that only holds folders, such as odoo/addons, is not the odoo package.
                continue
            near = not home or path.startswith(home + "/") or "/" not in home
            if near or home.split("/")[0] == path.split("/")[0]:
                return True
        return False

    def package(self, path, module):
        """The third-party package a module belongs to, or None when it is not one."""
        top = module.split(".")[0]
        if path.endswith(".py"):
            if module.startswith("odoo.addons."):
                return None if module.split(".")[2] in self.folders else "odoo"
            own = self.nearby(top, path, module)
            return None if own or top in STANDARD or hasattr(builtins, top) else top
        if path.endswith(JS):
            parts = module.split("/")
            if self.odoo and "/static/" in path:
                # Odoo's own web client: "@web/core/registry", or "web.core" in older versions.
                mine = re.split(r"[/.]", module.lstrip("@"))[0] in self.folders
                return None if mine or module.startswith(".") else "odoo"
            if (
                module.startswith((".", "/", "node:", "@/", "~", "#", "http"))
                or parts[0] in NODE
            ):
                return None
            return "/".join(parts[: 2 if module.startswith("@") else 1])
        if path.endswith(".go"):
            return (
                None
                if any(module.startswith(m) for m in self.go)
                else "/".join(module.split("/")[:3])
            )
        if path.endswith(".cs"):
            mine = any(
                s == module or s.startswith(module + ".") or module.startswith(s + ".")
                for s in self.spaces
            )
            return None if mine else top
        return (
            None
            if top.replace("_", "-") in self.folders or top in self.folders
            else top
        )


def find_source(root, package, near):
    """Where the package is installed, and its version."""
    chosen = settings().get("sources", {}).get(package)
    if chosen:
        return Path(chosen), ""
    for site in packages(root, near):
        for option in (site / package.replace("-", "_"), site / f"{package}.py"):
            if option.exists():
                return option, version(site, package)
    for path in near:
        for folder in Path(path).parents:
            option = root / folder / "node_modules" / package
            if (option / "package.json").is_file():
                found = re.search(
                    r'"version"\s*:\s*"([^"]+)"', (option / "package.json").read_text()
                )
                return option, found[1] if found else ""
    return None, ""


def packages(root, near):
    """Every site-packages folder close to this code, whatever its virtual environment is called."""
    for base in sorted({Path(p).parts[0] for p in near if "/" in p} | {""}):
        for config in sorted((root / base).glob("*/pyvenv.cfg")):
            yield from sorted(config.parent.glob("lib*/python3*/site-packages"))
        for name in (".venv", "venv"):
            yield from sorted((root / base).glob(f"{name}/lib/python3*/site-packages"))


def version(site, package):
    def same(name):
        return name.lower().replace("-", "_") == package.lower().replace("-", "_")

    for folder in site.glob("*.dist-info"):
        name, _, number = folder.name.removesuffix(".dist-info").rpartition("-")
        if same(name):
            return number
    return ""


def codebase(source):
    """Every function in a package. This reads the files and never imports them."""
    nodes, count = [], 0
    if source.is_file():
        files = [source]
    else:
        files = []
        for base, folders, names in os.walk(source):
            inside = SKIP - {
                "build",
                "dist",
                "target",
                "vendor",
                "external",
                "generated",
                "site-packages",
                "dist-packages",
            }
            folders[:] = sorted(
                d for d in folders if d not in inside and not d.startswith(".")
            )
            files += [
                Path(base) / n
                for n in sorted(names)
                if n.rsplit(".", 1)[-1] in LANG and ".min." not in n
            ]
    for file in files[:MOST_FILES]:
        path = file.name if source.is_file() else str(file.relative_to(source))
        try:
            if file.stat().st_size <= 512000 and not path.endswith(".d.ts"):
                nodes += parse(path, file.read_text(errors="replace"))
                count += 1
        except (SyntaxError, ValueError, OSError, RecursionError):
            continue
    seen = Counter()
    for n in nodes:
        seen[n["id"]] += 1
        if seen[n["id"]] > 1:
            n["id"] += f"#{seen[n['id']]}"
    edges = connect(nodes)
    keep = ("id", "path", "name", "line", "end", "technique", "complexity")
    return {
        "nodes": [{k: n[k] for k in keep} for n in nodes],
        "edges": edges,
        "files": count,
        "all": len(files),
    }


class Libraries(Adapter):
    name = "libraries"
    title = "Third-party code"
    about = "Every third-party codebase you rely on, as one closed box that opens to the parts you use"
    files = (
        "package.json",
        "requirements*.txt",
        "pyproject.toml",
        ".gitmodules",
        "plugin.cfg",
    )

    def vendored(self, place):
        """Folders of other people's code that are kept inside this project."""
        found = {}
        for path in place.files:
            m = re.fullmatch(r"((?:.+/)?addons/([^/]+))/plugin\.cfg", path)
            if m:
                name = re.search(r'^name="([^"]+)"', place.text(path), re.MULTILINE)
                about = re.search(r'^version="([^"]+)"', place.text(path), re.MULTILINE)
                found[m[1]] = (
                    name[1] if name else m[2],
                    about[1] if about else "",
                    "Godot add-on",
                )
        modules = place.root / ".gitmodules"
        if modules.is_file() and not modules.is_symlink():
            for folder in re.findall(
                r"^\s*path\s*=\s*(\S+)", modules.read_text(), re.MULTILINE
            ):
                found[folder] = (folder.rsplit("/", 1)[-1], "", "Git submodule")
        return found

    def map(self, place):
        own, nodes, edges = Own(place), {}, set()
        kept = self.vendored(place)
        for folder, (name, number, kind) in kept.items():
            box = f"@lib/{name}"
            nodes[box] = {
                "id": box,
                "kind": "library",
                "name": name,
                "side": True,
                "holds": [folder],
                "partial": True,
                "caption": kind,
                "facts": [
                    ["Folder", folder],
                    *([["Version", number]] if number else []),
                ],
            }
        code = [p for p in place.code if not any(p.startswith(f + "/") for f in kept)]
        parts, where = defaultdict(set), defaultdict(set)
        for path, found in place.each(code, uses):
            for line, module, what in found:
                package = own.package(path, module)
                if not package:
                    continue
                where[package].add(path)
                who = place.owner(path, line)
                if what:
                    parts[package].add(what)
                    edges.add((who, f"@lib/{package}:{what}"))
                else:
                    edges.add((who, f"@lib/{package}"))
        for package, paths in where.items():
            source, number = find_source(place.root, package, sorted(paths))
            used = len(parts[package])
            box = f"@lib/{package}"
            if box in nodes:
                continue
            nodes[box] = {
                "id": box,
                "kind": "library",
                "name": package,
                "side": True,
                "opens": bool(used),
                "partial": bool(source),
                "source": str(source or ""),
                "parts": sorted(parts[package]),
                "count": used,
                "caption": f"{used} part{'' if used == 1 else 's'} used"
                if used
                else "Imported",
                "facts": [
                    *([["Version", number]] if number else []),
                    ["Files that use it", len(paths)],
                    [
                        "Its source",
                        home_of(source) if source else "Not on this computer",
                    ],
                ],
            }
        # An arrow to a part says more than the arrow for the import above it.
        exact = {(a.split(":")[0], b.split(":")[0]) for a, b in edges if ":" in b}
        rows = [
            [a, b, "uses" if ":" in b else "imports"]
            for a, b in sorted(edges)
            if ":" in b or (a.split(":")[0], b) not in exact
        ]
        return list(nodes.values()), rows

    def inside(self, project, node):
        box, parts = node["id"], node.get("parts")
        if parts is None:
            return None
        graph = {"nodes": [], "edges": []}
        if node["source"] and Path(node["source"]).exists():
            source = Path(node["source"])
            stamp = f"{source}|{node['facts']}|{source.stat().st_mtime_ns}"
            graph = keep_inside(
                f"library {source}", digest(stamp), lambda: codebase(source)
            )
        nodes = [
            {**n, "id": f"{box}/{n['id']}", "path": f"{box}/{n['path']}"}
            for n in graph["nodes"]
        ]
        by_name = defaultdict(list)
        for n in nodes:
            by_name[n["name"]].append(n)
            by_name[n["name"].rpartition(".")[0]].append(n)
        seat = {}
        for part in parts:
            found = by_name.get(part) or by_name.get(part.split(".")[-1]) or ()
            # A class stands for its constructor. Public code sits higher up than its helpers.
            hit = min(
                (
                    n
                    for n in found
                    if n["name"]
                    in (
                        part,
                        part.split(".")[-1],
                        f"{part}.__init__",
                        f"{part}.constructor",
                    )
                ),
                key=lambda n: ("/test" in n["path"], n["path"].count("/"), n["path"]),
                default=None,
            )
            if not hit:
                hit = {
                    "id": f"{box}:{part}",
                    "path": box,
                    "name": part,
                    "line": 0,
                    "end": 0,
                    "icon": "part",
                }
                nodes.append(hit)
            hit["used"] = True
            seat[f"{box}:{part}"] = hit["id"]
        links = [
            [a, seat[b], what]
            for a, b, what, *_ in drawn(project)["edges"]
            if b in seat
        ]
        return {
            "nodes": nodes,
            "edges": [[f"{box}/{a}", f"{box}/{b}"] for a, b in graph["edges"]],
            "links": links,
        }

    def source(self, project, node, at):
        source = node.get("source")
        inner = at.removeprefix(node["id"] + "/")
        if not source or inner == at:
            return None, "Its source is not on this computer", None
        path = inner.split(":")[0]
        source = Path(source)
        file = source if source.is_file() else source / path
        try:
            if not file.resolve().is_relative_to(source.resolve()):
                raise OSError("Outside the package")
            text = file.read_text(errors="replace")
            found = next(
                n
                for n in parse(path, text)
                if n["name"] == inner.split(":", 1)[1].split("#")[0]
            )
        except (OSError, StopIteration, SyntaxError, ValueError):
            return None, "This part could not be found in the source", None
        return (
            "\n".join(text.splitlines()[found["line"] - 1 : found["end"]]),
            None,
            None,
        )


ADAPTER = Libraries()


def main():
    if len(sys.argv) != 3 or not Path(sys.argv[2]).expanduser().is_dir():
        raise SystemExit("Usage: python -m codeatlas.adapters.libraries PACKAGE FOLDER")
    folder = str(Path(sys.argv[2]).expanduser().resolve())
    configure(lambda data: data.setdefault("sources", {}).update({sys.argv[1]: folder}))
    tell()
    print(f"{sys.argv[1]} is now read from {folder}")


if __name__ == "__main__":
    main()
