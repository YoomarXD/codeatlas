"""Shows each reversed binary as its own closed box, with names that update while agents work.

A Ghidra script writes a binary's functions and calls to <data folder>/ghidra. New names then come
from the script itself in the Ghidra window, or from a running pyghidra-mcp server, which is only
ever read. Code that cites an address, such as "ghidra 0x00e73f60", gets an arrow to that function.

python -m codeatlas.adapters.ghidra 'Project name' /path/to/project.gpr [--program NAME] [--mcp URL]
"""

import json
import logging
import re
import threading
import time
import urllib.request
from bisect import bisect_right
from collections import Counter

from ... import store
from ...layers import Adapter, ago, drawn

logger = logging.getLogger(__name__)
DEFAULT = re.compile(r"^(?:thunk_)?(?:FUN|SUB|LAB|sub|fcn|j)_?[0-9a-fA-F]{4,}$")
NAMED = "^(?!(?:thunk_)?FUN_[0-9a-f]+$)"
CITED = re.compile(r"\b(?:0x|FUN_|sub_)([0-9a-fA-F]{5,16})\b")
FAMILY = re.compile(r"^(?:thunk_)?([A-Za-z][A-Za-z0-9]{2,}?)_")
BOX = "@bin/"


def folder():
    return store.HOME / "ghidra"


def plain(address):
    """Addresses come as 00e73f60, 0xe73f60 or ram:00e73f60. This makes them one."""
    return address.rsplit(":", 1)[-1].removeprefix("0x").lstrip("0").upper() or "0"


def cited(path, text):
    return [
        (i, plain(m[1]), line)
        for i, line in enumerate(text.splitlines(), 1)
        for m in CITED.finditer(line)
        if len(line) < 4000
    ]


class Binary:
    """One exported program, and the names it was given since."""

    def __init__(self, file):
        self.file = file
        self.stamp = file.stat().st_mtime_ns
        data = json.loads(file.read_text())
        self.project, self.program = data["project"], data["program"]
        self.language, self.path = data["language"], data["path"]
        self.functions = {
            plain(a): (n, size, thunk) for a, n, size, thunk in data["functions"]
        }
        self.starts = sorted(int(a, 16) for a in self.functions)
        self.calls = [(plain(a), plain(b)) for a, b in data["calls"]]
        # address -> [name, when]. Kept in a file, so a restart does not make old names look new.
        self.names_file = file.with_suffix(".names")
        self.names = {}
        if self.names_file.exists():
            self.names = json.loads(self.names_file.read_text())
            if self.names_file.stat().st_mtime_ns < self.stamp:
                # The export is newer. Keep when a name was given, but not names it replaced.
                self.names = {
                    a: row
                    for a, row in self.names.items()
                    if a in self.functions and row[0] == self.functions[a][0]
                }
        self.renames, self.read = file.with_suffix(".renames"), 0
        self.asked = self.wait = 0
        self.busy = threading.Lock()
        self.version, self.reachable, self.session = 0, False, None

    def name(self, address):
        return self.names.get(address, self.functions[address])[0]

    def rename(self, rows, when=None):
        """Record names that differ from the known ones."""
        fresh = {
            a: [name, time.time() if when is None else when]
            for a, name in dict(rows).items()
            if a in self.functions and name != self.name(a)
        }
        if fresh:
            self.names = self.names | fresh
            self.version += 1
            tmp = self.names_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.names))
            tmp.replace(self.names_file)
        return len(fresh)

    def follow(self):
        """Pick up new names. A running server is asked in the background, so nobody waits for it."""
        if self.renames.exists():
            size = self.renames.stat().st_size
            if size != self.read:
                with self.renames.open() as f:
                    f.seek(self.read if size > self.read else 0)
                    text = f.read()
                self.read = size
                rows = [r.split("\t", 1) for r in text.splitlines() if "\t" in r]
                self.rename([(plain(a), name) for a, name in rows])
        url = settings().get(self.program)
        if (
            url
            and time.monotonic() > self.asked + self.wait
            and self.busy.acquire(blocking=False)
        ):
            threading.Thread(target=self.ask, args=(url,), daemon=True).start()

    def ask(self, url):
        start = time.monotonic()
        try:
            # Only names someone gave. Listing every function of a big binary takes several times longer.
            found = self.call(
                url,
                "search_symbols_by_name",
                query=NAMED,
                functions_only=True,
                limit=len(self.functions) * 2,
            )
            rows = {plain(s["address"]): full(s) for s in json.loads(found)["symbols"]}
            for a in self.functions:
                # One that went back to its default name is missing from the list.
                if a not in rows and not DEFAULT.match(self.name(a)):
                    rows[a] = f"FUN_{a.zfill(8).lower()}"
            # The first look finds names of any age, so they do not count as new.
            self.rename(rows.items(), when=None if self.names else 0)
            self.reachable = True
        except (OSError, ValueError, KeyError) as error:
            logger.info("No names from Ghidra for %s: %s", self.program, error)
            self.reachable = False
        finally:
            took = time.monotonic() - start
            # A big binary takes a while to list. Stay a small part of what the server does.
            self.asked, self.wait = time.monotonic(), max(20, 15 * took)
            self.busy.release()

    def call(self, url, tool, **arguments):
        """One read-only request to pyghidra-mcp."""

        def post(body):
            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            }
            if self.session:
                headers["mcp-session-id"] = self.session
            request = urllib.request.Request(url, json.dumps(body).encode(), headers)
            with urllib.request.urlopen(request, timeout=120) as response:
                self.session = response.headers.get("mcp-session-id") or self.session
                text = response.read().decode()
            rows = [r[5:] for r in text.splitlines() if r.startswith("data:")] or [text]
            return json.loads(rows[-1]) if rows[-1].strip() else {}

        self.session = None
        client = {"name": "codeatlas", "version": "1"}
        first = {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": client,
        }
        post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": first})
        post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        params = {"name": tool, "arguments": {"binary_name": self.program, **arguments}}
        answer = post(
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": params}
        )
        if "error" in answer:
            raise ValueError(answer["error"])
        text = "".join(c.get("text", "") for c in answer["result"].get("content", []))
        if answer["result"].get("isError"):
            raise ValueError(text[:300])
        return text

    def groups(self):
        """Folders for the functions: by namespace, by the first word of the name, or by address."""
        words = {}
        for a in self.functions:
            name = self.name(a)
            if DEFAULT.match(name):
                words[a] = None
            elif "::" in name:
                space = name.split("::")[0]
                words[a] = "Imported" if space == "<EXTERNAL>" else space
            else:
                m = FAMILY.match(name)
                words[a] = m[1] if m else ""
        size = Counter(words.values())
        return {
            a: f"Unnamed/{a.zfill(8)[:-4]}"
            if w is None
            else w
            if w and size[w] > 2
            else "Other names"
            for a, w in words.items()
        }

    def at(self, address, exact):
        """The function at an address, or around it."""
        if address in self.functions or exact:
            return address if address in self.functions else None
        value = int(address, 16)
        i = bisect_right(self.starts, value) - 1
        if i < 0:
            return None
        start = f"{self.starts[i]:X}"
        return start if value < self.starts[i] + self.functions[start][1] else None


def full(symbol):
    space = re.sub(r" \(\w+\)$", "", symbol.get("namespace") or "")
    name = symbol["name"]
    return (
        name
        if space in ("", "Global") or name.startswith(space)
        else f"{space}::{name}"
    )


def settings():
    """Which running server knows each program."""
    file = folder() / "servers.json"
    return json.loads(file.read_text()) if file.exists() else {}


class Ghidra(Adapter):
    name = "ghidra"
    title = "Ghidra binaries"
    about = "Binaries you reverse in Ghidra, with names that update live and arrows from code that cites them"

    def __init__(self):
        self.open = {}
        self.lock = threading.Lock()

    def binaries(self, project):
        with self.lock:
            for file in sorted(folder().glob("*.json")) if folder().is_dir() else ():
                known = self.open.get(file)
                if file.name != "servers.json" and (
                    not known or known.stamp != file.stat().st_mtime_ns
                ):
                    self.open[file] = Binary(file)
            return [
                b for f, b in self.open.items() if b.project == project and f.exists()
            ]

    def map(self, place):
        nodes, edges = [], {}
        binaries = self.binaries(place.project)
        for b in binaries:
            nodes.append(
                {
                    "id": BOX + b.program,
                    "kind": "binary",
                    # pyghidra-mcp adds part of a hash to the names of what it imports.
                    "name": re.sub(r"-[0-9a-f]{6}$", "", b.program),
                    "side": True,
                    "opens": True,
                    "partial": True,
                    "count": len(b.functions),
                    "caption": "Reversed in Ghidra",
                    "facts": [
                        ["Functions", f"{len(b.functions):,}"],
                        ["Calls", f"{len(b.calls):,}"],
                        ["Processor", b.language],
                    ],
                }
            )
        for path, found in place.each(place.code, cited) if binaries else ():
            for line, address, text in found:
                told = "ghidra" in text.lower() or "FUN_" in text
                # A line can say which build it means. Otherwise the first binary that fits counts.
                words = set(re.findall(r"\w{3,}", text))
                order = sorted(
                    binaries,
                    key=lambda b: -sum(w in b.program for w in words),
                )
                for b in order:
                    at = b.at(address, exact=not told)
                    if at:
                        who = place.owner(path, line, ahead=3)
                        edges[who, f"{BOX}{b.program}:{at}"] = "rebuilt from"
                        break
        for n in nodes:
            n["partial"] = any(b.startswith(n["id"] + ":") for _, b in edges)
        return nodes, [[a, b, what] for (a, b), what in edges.items()]

    def live(self, project, nodes):
        result = {}
        for b in self.binaries(project):
            b.follow()
            hour = sum(ts > time.time() - 3600 for _, ts in b.names.values())
            result[BOX + b.program] = {
                "tone": "ok" if b.reachable or hour else "",
                "text": f"{hour:,} named this hour"
                if hour
                else "Names are live"
                if b.reachable
                else "",
                "stamp": f"{b.stamp}-{b.version}",
            }
        return result

    def find(self, project, node):
        return next(b for b in self.binaries(project) if BOX + b.program == node["id"])

    def inside(self, project, node):
        b, box = self.find(project, node), node["id"]
        groups = b.groups()
        ids = {a: f"{box}/{groups[a]}:{a}" for a in b.functions}
        cites = [e for e in drawn(project)["edges"] if e[1].startswith(box + ":")]
        used = {e[1][len(box) + 1 :] for e in cites}
        nodes = []
        for a, (_, size, thunk) in b.functions.items():
            name, when = b.name(a), b.names.get(a, [None, 0])[1]
            nodes.append(
                {
                    "id": ids[a],
                    "path": f"{box}/{groups[a]}",
                    "name": name,
                    "line": 0,
                    "end": 0,
                    "address": a.zfill(8),
                    "size": size,
                    "caption": f"Named {ago(when)}" if when else a.zfill(8),
                    "fresh": when > time.time() - 3600,
                    "icon": "thunk" if thunk else "function",
                    "used": a in used,
                }
            )
        return {
            "nodes": nodes,
            "edges": [[ids[x], ids[y]] for x, y in b.calls if x in ids and y in ids],
            "links": [
                [a, ids[to[len(box) + 1 :]], what]
                for a, to, what in cites
                if to[len(box) + 1 :] in ids
            ],
            "stamp": f"{b.stamp}-{b.version}",
        }

    def source(self, project, node, at):
        b, address = self.find(project, node), at.rsplit(":", 1)[-1]
        url = settings().get(b.program)
        if not url:
            return (
                None,
                "Connect a running pyghidra-mcp server to see decompiled code",
                None,
            )
        try:
            found = json.loads(
                b.call(
                    url, "decompile_function", name_or_address="0x" + address.lower()
                )
            )
        except (OSError, ValueError):
            return None, "Ghidra did not answer", None
        return found["code"], None, "c"


ADAPTER = Ghidra()
