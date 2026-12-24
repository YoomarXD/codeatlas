"""The one interface between the core and its adapters.

An adapter adds nodes, arrows and live status to the map. Each is one module in codeatlas/adapters
with an ADAPTER in it, and the core works the same when any of them, or the whole folder, is gone.

A node is a dict with an id, a kind, a name and a layer. Ids start with "@" and read like a path, so
"@lib/flask/app.py" lies inside "@lib/flask". Optional keys:
  path     where the file is. The node sits in that folder of the diagram
  parent   the box to sit in instead
  side     True puts it at the edge, next to the code instead of in it
  holds    folders of this project to draw inside this box
  opens    True when inside() can fill it
  partial  True when it opens to only the used parts, and a button shows the rest
  aside    True for something that is only there to look up, so names in text never mean it
  aka      ids that mean the same thing. Adapters can agree on one node without knowing each other
  unknown  True when nobody knows yet what this is. It can then be sent back with a note
  caption, shape, icon, facts, count, project
An edge is [from, to, what]. Either end can be a function, a file, a folder or a node. An end that is
not on screen settles on the closest box around it. A fourth item, True, says the link was only seen
while running, and is not in the code.
"""

import contextlib
import importlib
import json
import logging
import pkgutil
import time
import urllib.request
import zlib
from bisect import bisect_right
from collections import defaultdict
from fnmatch import fnmatch
from functools import cached_property, lru_cache
from pathlib import Path

from .store import WAKE, database, listing, load, projects, settings
from .structure import LANG, SECRET

logger = logging.getLogger(__name__)
FOLDER = "codeatlas.adapters"
CROWD = 2500
OFF = (
    "numbers",
    "stats",
    "allwords",
    "rough",
    "explainer",
)  # Layers that stay off until asked for


class Adapter:
    name = title = about = ""
    draws = True  # Has a layer of its own to switch in the toggle panel
    files = ()  # Names of files, besides code, whose edits change what map() returns
    blueprint = None  # Extra routes, for an adapter with its own API

    def problem(self):
        """Why this adapter cannot work on this computer, or an empty string."""
        return ""

    def reader(self, root):
        """An object that supplies ready-made functions, so the core does not parse those files."""

    def map(self, place):
        """All nodes and edges this adapter adds to a project."""
        return [], []

    def live(self, project, nodes):
        """Status by node id: tone (ok, warn, bad or off), text, and a stamp when its inside changes."""
        return {}

    def tick(self, registry):
        """Called every few seconds by the watcher. Returns the projects whose map just changed."""
        return ()

    def inside(self, project, node):
        """What a node opens to: {"nodes", "edges", "links", "stamp"}, or None. See level()."""

    def source(self, project, node, at):
        """The code of one function inside a node: (code, reason, language)."""
        return None, "Its code is not available", None


@lru_cache
def installed():
    found = {}
    try:
        folder = importlib.import_module(FOLDER)
    except ModuleNotFoundError:
        return found
    for info in pkgutil.iter_modules(folder.__path__):
        try:
            found[info.name] = importlib.import_module(f"{FOLDER}.{info.name}").ADAPTER
        except Exception:
            logger.exception("Adapter %s could not be loaded", info.name)
    return found


def active():
    chosen = settings()["adapters"]
    return [
        a for k, a in installed().items() if chosen.get(k, True) and not a.problem()
    ]


def describe():
    chosen = settings()["adapters"]
    return [
        {
            "name": k,
            "title": a.title,
            "about": a.about,
            "draws": a.draws,
            "on": chosen.get(k, True),
            "problem": a.problem(),
        }
        for k, a in installed().items()
    ]


def reader(root):
    return next(filter(None, (a.reader(root) for a in active())), None)


def cares(name):
    """Whether an edit of this file, which is not code, can change the map."""
    return any(fnmatch(name, pattern) for a in active() for pattern in a.files)


class Place:
    """A project as an adapter sees it."""

    def __init__(self, project, root, snap=None):
        self.project, self.root = project, root
        self.snap = snap or load(project) or {"nodes": [], "edges": []}
        self.registry = projects()

    @cached_property
    def files(self):
        return listing(self.root)[1]

    @cached_property
    def code(self):
        return [p for p in self.files if p.rsplit(".", 1)[-1] in LANG]

    @cached_property
    def functions(self):
        """Functions by file, in order of their first line."""
        found = defaultdict(list)
        for n in self.snap["nodes"]:
            found[n["path"]].append(n)
        for rows in found.values():
            rows.sort(key=lambda n: n["line"])
        return found

    def owner(self, path, line, ahead=0):
        """The innermost function around a line, or else the file. A comment can sit just ahead of one."""
        rows = self.functions.get(path, [])
        at = bisect_right([n["line"] for n in rows], line)
        around = [n for n in rows[:at] if n["end"] >= line]
        if around:
            return around[-1]["id"]
        if at < len(rows) and rows[at]["line"] - line <= ahead:
            return rows[at]["id"]
        return path

    def text(self, path, most=512000):
        target = self.root / path
        try:
            if target.resolve() == target and target.stat().st_size <= most:
                return target.read_text(errors="replace")
        except OSError:
            pass
        return ""

    def each(self, paths, extract):
        """Run extract(path, text) on every file, but only once per version of it."""
        for path in paths:
            try:
                stat = (self.root / path).stat()
            except OSError:
                continue
            key = (extract.__module__, extract.__name__, str(self.root), path)
            seen = _seen.get(key)
            if not seen or seen[0] != (stat.st_mtime_ns, stat.st_size):
                found = extract(path, self.text(path))
                seen = _seen[key] = ((stat.st_mtime_ns, stat.st_size), found)
            yield path, seen[1]


_seen = {}


def survey(project, root, only=None):
    """Let every active adapter draw its part, and keep the result. One that fails keeps its last one."""
    place = Place(project, root)
    for adapter in active():
        if not adapter.draws or only not in (None, adapter.name):
            continue
        try:
            nodes, edges = adapter.map(place)
        except Exception:
            logger.exception("%s could not map %s", adapter.name, project)
            continue
        for node in nodes:
            node["layer"] = adapter.name
        if adapter.name == "libraries":
            additions(project, nodes, edges)
        body = zlib.compress(json.dumps([nodes, edges]).encode(), 3)
        with database() as db:
            db.execute(
                "insert or replace into layers values(?,?,?)",
                (project, adapter.name, body),
            )


def additions(project, nodes, edges):
    """Compare with the last actual survey. The initial inventory is never news."""
    from .agents import attribution

    with database() as db:
        row = db.execute(
            "select body from layers where project=? and adapter='libraries'",
            (project,),
        ).fetchone()
        if not row:
            return
        previous = {n["id"]: n for n in json.loads(zlib.decompress(row[0]))[0]}
        now = time.time()
        prior = db.execute(
            "select ts from snapshots where project=? order by id desc limit 1 offset 1",
            (project,),
        ).fetchone()
        author = attribution(
            db, project, max(now - 604800, prior[0] if prior else now - 60), now
        )
        for n in nodes:
            key = n["id"]
            if key in previous:
                if previous[key].get("added"):
                    n["added"] = previous[key]["added"]
                continue
            paths = {a.split(":")[0] for a, b, *_ in edges if b.split(":")[0] == key}
            by = max(
                (who for path in paths if (who := author(path))),
                key=lambda a: a["ts"],
                default={},
            )
            n["added"] = {
                "ts": now,
                "agent": by.get("agent", ""),
                "sure": by.get("sure", False),
            }


def tick(registry):
    """Let adapters that watch something running look again, and redraw only what moved."""
    for adapter in active():
        try:
            for name in adapter.tick(registry):
                survey(name, registry[name], adapter.name)
        except Exception:
            logger.exception("%s could not look again", adapter.name)


def drawn(project):
    """The nodes and edges of every active adapter, with nodes that mean the same thing joined."""
    names = [a.name for a in active() if a.draws]
    with database() as db:
        rows = dict(
            db.execute("select adapter,body from layers where project=?", (project,))
        )
    nodes, edges = {}, []
    for name in names:
        if name in rows:
            more, links = json.loads(zlib.decompress(rows[name]))
            nodes |= {n["id"]: n for n in more}
            edges += links
    same, claimed = {}, {}
    for n in list(nodes.values()):
        others = [o for o in n.get("aka", ()) if o]
        # Two adapters that claim the same thing mean one node. The one that comes first draws it.
        first = next(
            (
                claimed[o][0]
                for o in others
                if o in claimed and claimed[o][1] != n["layer"]
            ),
            n["id"],
        )
        if first != n["id"]:
            same[n["id"]] = first
        for other in others:
            same[other] = first
            claimed.setdefault(other, (first, n["layer"]))
    for other in same:
        nodes.pop(other, None)
    for n in nodes.values():
        if n.get("parent") in same:
            n["parent"] = same[n["parent"]]
    joined = {}
    for a, b, what, *seen in edges:
        a, b = same.get(a, a), same.get(b, b)
        # What the code says about a link beats having seen it run.
        if a != b and ((a, b) not in joined or (joined[a, b][1:] and not any(seen))):
            joined[a, b] = [what, True] if any(seen) else [what]
    return {
        "stamp": zlib.crc32(b"".join(rows[n] for n in names if n in rows)),
        "nodes": list(nodes.values()),
        # The fourth place is for rough arrows, which only opened boxes have. See level().
        "edges": [
            [a, b, what, False, True] if seen else [a, b, what]
            for (a, b), (what, *seen) in joined.items()
        ],
    }


def status(project):
    """Live status from every adapter that drew something here."""
    layer = drawn(project)
    result = {}
    for adapter in active():
        mine = [n for n in layer["nodes"] if n["layer"] == adapter.name]
        if mine:
            try:
                result |= adapter.live(project, mine)
            except Exception:
                logger.exception("%s has no live status", adapter.name)
    return layer["stamp"], result


def owner_of(project, box):
    """The node and adapter behind an id, which can be anything inside the node."""
    for node in drawn(project)["nodes"]:
        if box == node["id"] or box.startswith((node["id"] + "/", node["id"] + ":")):
            return node, installed()[node["layer"]]
    return None, None


def evidence(project, node):
    """What the map knows about something without code of its own, for explaining it."""
    owner, adapter = owner_of(project, node)
    if not owner:
        return None
    layer, code = drawn(project), None
    if owner["id"] != node:
        with contextlib.suppress(Exception):
            code = adapter.source(project, owner, node)[0]
    users = [[a, what] for a, b, what, *_ in layer["edges"] if b == node]
    uses = [[b, what] for a, b, what, *_ in layer["edges"] if a == node]
    return {
        "name": owner["name"]
        if owner["id"] == node
        else node.removeprefix(owner["id"])[1:],
        "kind": owner["kind"],
        "belongs to": None if owner["id"] == node else owner["name"],
        "facts": owner.get("facts", []),
        "code": code[:3000] if code and not SECRET.search(code) else None,
        "used by": users[:12],
        "uses": uses[:12],
    }


def opened(project, box, whole):
    """What to show in a box that was just opened, or None."""
    node, adapter = owner_of(project, box)
    graph = node and adapter.inside(project, node)
    if not graph:
        return None
    whole = whole or not node.get("partial")
    return level(graph, box, whole) | {"id": box, "whole": whole}


def level(graph, box, whole, most=CROWD):
    """One level of a box: its functions, or its folders when there are too many to draw at once.

    graph["links"] are exact arrows from this project's code into the box. Nodes with "used" are the
    ones that code calls.
    """
    inner = [
        n
        for n in graph["nodes"]
        if n["path"] == box
        or n["path"].startswith(box + "/")
        or n["id"].startswith(box + ":")
    ]
    if not whole:
        inner = [n for n in inner if n.get("used")] or inner
    boxes, seat = {}, {}
    if len(inner) <= most:
        shown = inner
        seat = {n["id"]: n["id"] for n in inner}
    else:
        shown = []
        for n in inner:
            name, _, rest = n["path"][len(box) + 1 :].partition("/")
            if not name:
                shown.append(n)
                seat[n["id"]] = n["id"]
                continue
            key = f"{box}/{name}"
            b = boxes.setdefault(
                key,
                {
                    "id": key,
                    "kind": "folder",
                    "name": name,
                    "parent": box,
                    "opens": True,
                    "count": 0,
                    "used": False,
                },
            )
            if n.get("address"):
                b["kind"] = "group"
            elif not rest and "." in name:
                b["kind"] = "file"
            b["count"] += 1
            b["used"] |= bool(n.get("used"))
            seat[n["id"]] = key
        if len(boxes) == 1 and not shown:
            # A single folder is not a choice, so show what is in it.
            below = level(graph, next(iter(boxes)), whole, most)
            return below | {"wrap": [*boxes.values(), *below.get("wrap", [])]}
    edges = defaultdict(int)
    for a, b in graph["edges"]:
        if a in seat or b in seat:
            a, b = seat.get(a, a), seat.get(b, b)
            if a != b:
                edges[a, b] += 1
    return {
        "nodes": shown,
        "boxes": list(boxes.values()),
        # A rough edge joins folders. It gives way once either of them is opened.
        "edges": [[a, b, "calls", a in boxes or b in boxes] for a, b in edges],
        "links": [
            [a, seat[b], what, seat[b] in boxes]
            for a, b, what in graph.get("links", ())
            if b in seat
        ],
        "exact": "links" in graph,
        "stamp": graph.get("stamp"),
    }


def keep_inside(key, stamp, make):
    """Work out the inside of a large codebase once per version of it."""
    with database() as db:
        row = db.execute(
            "select stamp,body from insides where key=?", (key,)
        ).fetchone()
    if row and row[0] == stamp:
        return json.loads(zlib.decompress(row[1]))
    body = make()
    with database() as db:
        db.execute(
            "insert or replace into insides values(?,?,?)",
            (key, stamp, zlib.compress(json.dumps(body).encode(), 3)),
        )
    return body


def refresh(names=None):
    """Ask the watcher to look at these projects again soon."""
    WAKE.update(names or projects())


def tell(names=None):
    """The same from another process, such as a command. Without a running server, nothing is lost."""
    body = json.dumps({"projects": names}).encode()
    request = urllib.request.Request(
        "http://127.0.0.1:8741/api/refresh", body, {"Content-Type": "application/json"}
    )
    with contextlib.suppress(OSError):
        urllib.request.urlopen(request, timeout=10).close()


def ago(ts):
    s = max(0, time.time() - ts)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if s >= size:
            return f"{int(s // size)}{unit}"
    return "now"


def human(size):
    for unit in ("B", "KB", "MB"):
        if size < 1000:
            return f"{size:.0f} {unit}"
        size /= 1000
    return f"{size:.1f} GB"


def home_of(path):
    """Show a path the short way."""
    try:
        return "~/" + str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)
