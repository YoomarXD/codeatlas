"""What changed in each snapshot, and the source behind a function. Source is read on demand, never stored."""

import json
import subprocess

from .agents import attribution
from .store import database, git, history, load, newly_read, suffix
from .structure import LANG, digest, parse


def difference(db, project, old, new):
    """List the functions and connections that differ between two neighboring snapshots."""
    before = {n["id"]: n for n in old["nodes"]}
    unread = newly_read(old, new.get("languages", []))
    after = {n["id"]: n for n in new["nodes"] if suffix(n) not in unread}
    author = attribution(db, project, old["ts"], new["ts"])
    nodes = []
    for i, n in after.items():
        if i not in before or before[i]["version"] != n["version"]:
            by = n.get("by") or {}
            kind = "changed" if i in before else "added"
            nodes.append([i, kind, by.get("agent", ""), bool(by.get("sure"))])
    for i in before.keys() - after.keys():
        by = author(before[i]["path"]) or {}
        nodes.append([i, "removed", by.get("agent", ""), bool(by.get("sure"))])
    was = {tuple(e) for e in old["edges"]}
    now = {tuple(e) for e in new["edges"]}
    return {
        "nodes": sorted(nodes),
        "added": sorted(now - was),
        "removed": sorted(was - now),
    }


def steps(project):
    """Every snapshot, oldest first, with what changed in it. Each difference is worked out once."""
    rows = history(project)[::-1]
    with database() as db:
        known = dict(
            db.execute("select snapshot,body from steps where project=?", (project,))
        )
    result = []
    # Keep the last snapshot loaded, so a run of new ones loads each only once.
    previous = None
    for at, (sid, ts, rev, draft) in enumerate(rows):
        if sid in known:
            step = json.loads(known[sid])
        elif not at:
            step = {"nodes": [], "added": [], "removed": []}
        else:
            before = rows[at - 1][0]
            old = previous if previous and previous["id"] == before else None
            old = old or load(project, before)
            previous = load(project, sid)
            with database() as db:
                step = difference(db, project, old, previous)
                db.execute(
                    "insert or replace into steps values(?,?,?)",
                    (sid, project, json.dumps(step, separators=(",", ":"))),
                )
        result.append({"id": sid, "ts": ts, "rev": rev, "draft": draft, **step})
    return result


def functions(text, node):
    """Functions in a file that could be this one. Without a parser, only its old place can match."""
    if node["path"].rsplit(".", 1)[-1] in LANG:
        return parse(node["path"], text)
    code = "\n".join(text.splitlines()[node["line"] - 1 : node["end"]]).strip()
    return [node] if digest(code) == node["version"] else []


def body(root, rev, node):
    """Find the exact version of a function on disk or in its commit. Returns (code, reason)."""
    if node["secret"]:
        return None, "Hidden, because it may contain a secret"
    path = root / node["path"]

    def on_disk():
        if path.resolve() != path or not path.is_relative_to(root):
            raise OSError("Outside the project")
        return path.read_text()

    def committed():
        prefix = git(root, "rev-parse", "--show-prefix").decode().strip()
        return git(root, "show", f"{rev}:{prefix}{node['path']}").decode()

    for read in (on_disk, committed) if rev else (on_disk,):
        try:
            text = read()
            found = [
                n
                for n in functions(text, node)
                if n["name"] == node["name"] and n["version"] == node["version"]
            ]
        except (OSError, ValueError, SyntaxError, subprocess.CalledProcessError):
            continue
        if found:
            # An identical twin elsewhere in the file reads the same, so the nearest one will do.
            n = min(found, key=lambda n: abs(n["line"] - node["line"]))
            lines = text.splitlines()[n["line"] - 1 : n["end"]]
            return "\n".join(lines), None
    return None, "This version was never committed and is no longer on disk"
