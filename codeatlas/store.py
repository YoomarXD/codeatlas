import fnmatch
import json
import os
import sqlite3
import subprocess
import threading
import time
import zlib
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path

from .structure import LANG, connect, digest, parse

HOME = Path(os.getenv("CODEATLAS_HOME", "~/.local/state/codeatlas")).expanduser()
SETTINGS_LOCK = threading.Lock()
WAKE = set()  # Projects the watcher should look at again, whether or not a file changed
SKIP = {
    "node_modules",
    "vendor",
    "third_party",
    "external",
    ".venv",
    "venv",
    "dist",
    "build",
    "target",
    "__pycache__",
    "generated",
    "vendors",
    ".git",
    ".runtime",
    ".cache",
    "coverage",
    "site-packages",
    "dist-packages",
    "_vendor",
}


@contextmanager
def database():
    HOME.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(HOME / "atlas.sqlite", timeout=30)
    try:
        with db:
            yield db
    finally:
        db.close()


def init():
    with database() as db:
        db.executescript("""
        pragma journal_mode=wal;
        create table if not exists snapshots(id integer primary key, project, ts, rev, draft, checksum, body);
        create index if not exists history on snapshots(project,id);
        create table if not exists notes(project, signature, version, model, body, primary key(project,signature));
        create table if not exists generated(project,kind,stamp,body,ts,primary key(project,kind,stamp));
        create table if not exists feedback(id integer primary key,project,kind,node,identity,pattern,scope,reason,note,ts,sharing);
        create table if not exists spans(project, ts, snapshot, trace, span, parent, node, ms, dwell, error, size);
        create index if not exists timing on spans(project,snapshot,ts);
        create table if not exists usage(ts,project,agent,module,tokens,session,context);
        create table if not exists queue(project,node,signature,ts,primary key(project,node));
        create table if not exists budget(ts,project,model);
        create table if not exists alerts(ts,project,kind,message,revision);
        create table if not exists stamps(project primary key,stamp);
        create table if not exists health(project primary key,ts,error);
        create table if not exists touches(id primary key,project,path,ts,agent,thread,away);
        create index if not exists touched on touches(project,ts);
        create table if not exists runs(id,project,agent,thread,started,ended,primary key(id,project));
        create table if not exists edits(project,node,ts,agent,sure);
        create index if not exists edited on edits(project,ts);
        create table if not exists remarks(id integer primary key,project,node,agent,ts,body);
        create table if not exists steps(snapshot integer primary key,project,body);
        create table if not exists layers(project,adapter,body,primary key(project,adapter));
        create table if not exists insides(key primary key,stamp,body);
        create table if not exists numbers(project,name,value,primary key(project,name));
        create table if not exists context(id integer primary key,project,node,author,ts,body,before,state,undone);
        """)
        if "asked" not in {r[1] for r in db.execute("pragma table_info(queue)")}:
            db.execute("alter table queue add column asked")
        known = {r[1] for r in db.execute("pragma table_info(alerts)")}
        for column in (
            "node",
            "agent",
            "baseline",
            "resolved",
            "dismissed",
            "notified",
        ):
            if column not in known:
                db.execute(f"alter table alerts add column {column}")
        if "node" not in known:
            db.execute(
                """update alerts set node=message, message=case kind
                when 'Deeper loop nesting' then 'Its loops became more deeply nested'
                when 'New cycle' then 'Now calls back into itself through other functions'
                when 'Churn' then 'Changed many times in 7 days'
                else 'Looks like a key, token or password in the code' end
                where kind in ('Deeper loop nesting','New cycle','Possible secret','Churn')"""
            )
            db.execute(
                "update alerts set resolved=ts where kind in ('Large change','Model cap')"
            )
            # Findings from before notifications existed are not news.
            db.execute("update alerts set notified=ts")


def settings():
    path = HOME / "settings.json"
    saved = json.loads(path.read_text()) if path.exists() else {}
    return {
        "notify": ["Possible secret"],
        "layout": "",
        "layouts": {},
        "splits": {},
        "layers": {},
        "sketchDepth": "expand",
        "spotCount": 3,
        "adapters": {},
    } | saved


def configure(change):
    """Apply one change to the settings. The lock keeps concurrent requests from losing one."""
    with SETTINGS_LOCK:
        data = settings()
        change(data)
        path = HOME / "settings.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        tmp.replace(path)
        return data


def projects():
    custom = HOME / "projects.json"
    if custom.exists():
        return {
            k: Path(v).expanduser().resolve()
            for k, v in json.loads(custom.read_text()).items()
        }
    path = Path.home() / ".t3/userdata/statev2.sqlite"
    con = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        rows = con.execute(
            "select title,workspace_root from projection_projects where deleted_at is null and archived_at is null"
        ).fetchall()
        counts = Counter(name for name, _ in rows)
        return {
            name if counts[name] == 1 else name + " " + digest(root)[:6]: Path(
                root
            ).resolve()
            for name, root in rows
            if root
        }
    finally:
        con.close()


def git(root, *args):
    return subprocess.run(
        ["git", "--no-optional-locks", "-C", root, *args],
        capture_output=True,
        check=True,
    ).stdout


def foreign(root, names):
    """Tells whether a path belongs to a virtual environment or to a package that pip installed."""
    homes, single = set(), set()
    for path in names:
        folder, _, leaf = path.rpartition("/")
        if leaf == "pyvenv.cfg" and folder:
            homes.add(folder + "/")
        elif leaf == "RECORD" and folder.endswith(".dist-info"):
            # The record next to a package names everything that was installed with it.
            home = folder.rpartition("/")[0]
            try:
                rows = (root / path).read_text(errors="replace").splitlines()
            except OSError:
                continue
            for row in rows:
                top, inside, _ = row.partition("/")
                if inside and top not in ("", ".."):
                    homes.add(f"{home}/{top}/".lstrip("/"))
                elif not inside:
                    single.add(f"{home}/{row.split(',')[0]}".lstrip("/"))
    homes = tuple(homes)
    return lambda path: path in single or bool(homes) and path.startswith(homes)


def listing(root):
    """Every file Git would keep, without hidden, vendored, ignored or sensitive ones."""
    if not root.is_dir():
        raise FileNotFoundError(root)
    repo = (
        subprocess.run(
            ["git", "-C", root, "rev-parse", "--is-inside-work-tree"],
            check=False,
            capture_output=True,
        ).returncode
        == 0
    )
    rev = ""
    if repo:
        rev = subprocess.run(
            ["git", "-C", root, "rev-parse", "--verify", "HEAD"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        names = (
            git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
            .decode(errors="replace")
            .split("\0")
        )
    else:
        names = []
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in SKIP and not d.startswith(".")]
            names.extend(str((Path(base) / f).relative_to(root)) for f in files)
    ignore = root / ".codeatlasignore"
    patterns = (
        ignore.read_text().splitlines()
        if ignore.is_file() and not ignore.is_symlink()
        else []
    )
    kept, others = [], foreign(root, names)
    for path in sorted(set(names)):
        parts = path.split("/")
        if path and not (
            others(path)
            or any(d.startswith(".") or d in SKIP for d in parts)
            or any(fnmatch.fnmatch(path, pat) for pat in patterns)
            or any(
                x in parts[-1].lower()
                for x in [".min.", ".generated.", "secret", "credential", "private_key"]
            )
        ):
            kept.append(path)
    return rev, kept


def inventory(root, directories=None, suffixes=()):
    """The code files, with what is needed to notice a change. Adapters can add suffixes."""
    rev, names = listing(root)
    if directories is not None:
        directories.add(root)
        for name in names:
            directories.update(root / p for p in Path(name).parents)
    files = {}
    for path in names:
        ext = path.rsplit(".", 1)[-1]
        if ext not in LANG and ext not in suffixes:
            continue
        p = root / path
        if not p.is_file() or p.resolve() != p:
            continue
        stat = p.stat()
        if stat.st_size <= 512000:
            files[path] = (stat.st_mtime_ns, stat.st_size)
    return rev, files


def history(project):
    with database() as db:
        return db.execute(
            "select id,ts,rev,draft from snapshots where project=? order by id desc limit 2000",
            (project,),
        ).fetchall()


def load(project, sid=None):
    with database() as db:
        row = db.execute(
            "select id,ts,rev,draft,body from snapshots where project=? and (? is null or id=?) order by id desc limit 1",
            (project, sid, sid),
        ).fetchone()
    if row:
        i, ts, rev, draft, body = row
        return dict(
            json.loads(zlib.decompress(body)), id=i, ts=ts, rev=rev, draft=draft
        )


# One-off observations. They have no condition that can clear, so they expire after a day.
EVENTS = ("Large change", "New code without coverage", "Token spike")


def alert(db, project, kind, message, revision="", node=None, agent="", baseline=None):
    """Open an alert unless the same one is already open, including when it was dismissed."""
    if not db.execute(
        "select 1 from alerts where project=? and kind=? and resolved is null and node is ? and (? is not null or message=?)",
        (project, kind, node, node, message),
    ).fetchone():
        db.execute(
            "insert into alerts(ts,project,kind,message,revision,node,agent,baseline) values(?,?,?,?,?,?,?,?)",
            (time.time(), project, kind, message, revision, node, agent, baseline),
        )


def settle(db, project, kind, node=None):
    """Close alerts of this kind because the condition cleared, on one node or on all of them."""
    db.execute(
        "update alerts set resolved=? where project=? and kind=? and resolved is null and (? is null or node=?)",
        (time.time(), project, kind, node, node),
    )


def settle_nodes(db, project, nodes, looping):
    """Close alerts on nodes that were fixed or removed."""
    index = {n["id"]: n for n in nodes}
    files = {n["path"] for n in nodes}
    now = time.time()
    for row, kind, node, baseline in db.execute(
        "select rowid,kind,node,baseline from alerts where project=? and node is not null and resolved is null",
        (project,),
    ).fetchall():
        if node.startswith("@"):
            continue  # The adapter that drew it knows when its problem is over.
        inside = (
            [index[node]] if node in index else [n for n in nodes if n["path"] == node]
        )
        if (
            (node not in index and node not in files)
            or (kind == "Possible secret" and not any(n["secret"] for n in inside))
            or (kind == "New cycle" and node not in looping)
            or (
                kind == "Deeper loop nesting"
                and baseline is not None
                and inside[0]["depth"] <= baseline
            )
            or (
                kind == "Churn"
                and not any(
                    len([t for t in n.get("changes", []) if t > now - 604800]) >= 8
                    for n in inside
                )
            )
        ):
            db.execute("update alerts set resolved=? where rowid=?", (now, row))


def cycles(edges):
    # Iterative DFS keeps long call chains off the Python stack.
    graph = defaultdict(list)
    for a, b in edges:
        if a != b:
            graph[a].append(b)
    seen, active, found = set(), set(), set()
    for start in list(graph):
        stack = [(start, False)]
        while stack:
            n, done = stack.pop()
            if done:
                active.remove(n)
            elif n in active:
                found.add(n)
            elif n not in seen:
                seen.add(n)
                active.add(n)
                stack.append((n, True))
                stack.extend((k, False) for k in graph[n])
    return found


def measure(project):
    """Keep per-project numbers for Grafana, so scrapes never decompress a snapshot."""
    snap = load(project)
    if not snap:
        return
    nodes, week = snap["nodes"], time.time() - 604800
    churn = [len([t for t in n.get("changes", []) if t > week]) for n in nodes]
    values = {
        "snapshot": snap["id"],
        "functions": len(nodes),
        "connections": len(snap["edges"]),
        "deepest_loop": max((n["depth"] for n in nodes), default=0),
        "churn_max": max(churn, default=0),
        "changed_functions": sum(c > 0 for c in churn),
        "secrets": sum(n["secret"] for n in nodes),
        "parse_errors": len(snap["errors"]),
    }
    with database() as db:
        db.executemany(
            "insert or replace into numbers values(?,?,?)",
            [(project, k, v) for k, v in values.items()],
        )


# Languages that snapshots from before this list existed could contain.
FIRST = sorted(LANG.keys() - {"cs", "gd"})


def newly_read(old, languages):
    """Suffixes this snapshot could not read. Code in them is not news when it first shows up."""
    return set(languages) - set(old.get("languages", FIRST)) if old else set()


def suffix(node):
    return node["path"].rsplit(".", 1)[-1]


def scan(project, root, inv=None, reader=None):
    """Save a snapshot if the code changed. A reader supplies functions from a ready-made index."""
    from .agents import attribution

    rev, files = inv or inventory(root, suffixes=reader.suffixes if reader else ())
    by_reader = [reader.stamp] if reader else []
    stamp = digest(json.dumps([2, str(root), rev, files, *by_reader]))
    with database() as db:
        if db.execute(
            "select stamp from stamps where project=?", (project,)
        ).fetchone() == (stamp,):
            return []
    old = load(project)
    dirty = set(files)
    prefix = ""
    if rev:
        prefix = git(root, "rev-parse", "--show-prefix").decode().strip()
        dirty = set(
            git(root, "diff", "--relative", "--name-only", "-z", rev, "--", ".")
            .decode(errors="replace")
            .split("\0")
        )
        dirty.update(
            git(root, "ls-files", "--others", "--exclude-standard", "-z")
            .decode(errors="replace")
            .split("\0")
        )
    errors, nodes, base, paths = [], [], [], {}
    dirty = {
        p
        for p in dirty
        if p in files
        or (p and p.rsplit(".", 1)[-1] in LANG and not (root / p).exists())
    }
    was = {n["id"]: n for n in old["nodes"]} if old else {}

    def read(path, text):
        ready = reader and reader.read(path, text)
        if ready is not None:
            for n in ready:
                p = was.get(n["id"])
                if p and p["version"] == n["version"]:
                    # The index has no loop facts, so keep better ones from an earlier parse.
                    keep = ("shape", "depth", "technique", "complexity")
                    n.update({k: p[k] for k in keep})
            return ready
        if path.rsplit(".", 1)[-1] not in LANG:
            # The index is behind, and only the index can read this language.
            return facts_of(old, path)
        return parse(path, text)

    for path in files:
        try:
            text = (root / path).read_text()
            if (
                "generated" in text[:250].lower()
                and "do not edit" in text[:500].lower()
            ):
                continue
            paths[path] = digest(text)
            current = read(path, text)
            texts = [n.pop("text", None) for n in current]
            if rev and path in dirty:
                before = subprocess.run(
                    ["git", "-C", root, "show", f"{rev}:{prefix}{path}"],
                    check=False,
                    capture_output=True,
                )
                if not before.returncode:
                    committed = before.stdout.decode()
                    base.extend(
                        parse(path, committed)
                        if path.rsplit(".", 1)[-1] in LANG
                        else [
                            dict(n)
                            for n, code in zip(current, texts, strict=True)
                            if code and code in committed
                        ]
                    )
            elif rev:
                base.extend(dict(n) for n in current)
            nodes.extend(current)
        except (SyntaxError, ValueError, OSError, RecursionError) as exc:
            errors.append(f"{path} ({type(exc).__name__})")
    if rev:
        for path in dirty - files.keys():
            if not (root / path).exists() and not any(
                d in SKIP or d.startswith(".") for d in Path(path).parts
            ):
                try:
                    base.extend(
                        parse(path, git(root, "show", f"{rev}:{prefix}{path}").decode())
                    )
                except (
                    ValueError,
                    SyntaxError,
                    subprocess.CalledProcessError,
                    RecursionError,
                ):
                    errors.append(path)
    by_reader = [reader.name] if reader else []
    checksum = digest(json.dumps([2, str(root), paths, rev, errors, *by_reader]))
    with database() as db:
        last = db.execute(
            "select checksum from snapshots where project=? order by id desc limit 1",
            (project,),
        ).fetchone()
        if last and last[0] == checksum:
            db.execute("insert or replace into stamps values(?,?)", (project, stamp))
            return []

    def prepare(items):
        counts = Counter()
        for n in items:
            counts[n["id"]] += 1
            if counts[n["id"]] > 1:
                n["id"] += "#" + str(counts[n["id"]])
        return connect(items)

    edges = prepare(nodes)
    base_edges = prepare(base)
    versions = {n["id"]: n["version"] for n in base}
    for n in nodes:
        n["draft"] = versions.get(n["id"]) != n["version"]
    draft = bool(dirty)
    languages = sorted({*LANG, *(reader.suffixes if reader else ())})
    unread = newly_read(old, languages)
    prev = old["nodes"] if old else base
    prior = {n["id"]: n for n in prev}
    now = time.time()
    seen = {n["signature"] for n in prev}
    keys = {n["id"] for n in nodes}
    changed = []
    with database() as db:
        author = attribution(db, project, old["ts"] if old else now - 3600, now)
        if draft and rev and (not old or old["rev"] != rev):
            snapshot(
                db,
                project,
                rev,
                False,
                base,
                base_edges,
                [],
                [],
                now - 0.001,
                rev,
                languages,
            )
        for n in nodes:
            p = prior.get(n["id"])
            n["changes"] = [t for t in (p or {}).get("changes", []) if t > now - 604800]
            if p and p.get("by"):
                n["by"] = p["by"]
            if suffix(n) in unread:
                continue
            if not p or p["version"] != n["version"]:
                by = author(n["path"]) if old or n["draft"] else None
                agent = by["agent"] if by else ""
                n.pop("by", None)
                if by:
                    n["by"] = by
                    db.execute(
                        "insert into edits values(?,?,?,?,?)",
                        (project, n["id"], now, agent, by["sure"]),
                    )
                if old or n["draft"]:
                    n["changes"].append(now)
                if n["secret"] and n["draft"]:
                    alert(
                        db,
                        project,
                        "Possible secret",
                        "Looks like a key, token or password in the code",
                        rev,
                        n["id"],
                        agent,
                    )
                if p and p["depth"] < n["depth"]:
                    alert(
                        db,
                        project,
                        "Deeper loop nesting",
                        f"Loops went from {p['depth']} to {n['depth']} deep",
                        rev,
                        n["id"],
                        agent,
                        p["depth"],
                    )
                if len(n["changes"]) >= 8:
                    alert(
                        db,
                        project,
                        "Churn",
                        f"Changed {len(n['changes'])} times in 7 days",
                        rev,
                        n["id"],
                        agent,
                    )
            if (
                n["signature"] not in seen
                and (old or n["draft"])
                and (not p or p["version"] != n["version"])
            ):
                changed.append(n)
                if old and not n["test"] and not n["secret"]:
                    db.execute(
                        """insert into queue(project,node,signature,ts) values(?,?,?,?)
                        on conflict(project,node) do update set signature=excluded.signature,ts=excluded.ts""",
                        (project, n["id"], n["signature"], now),
                    )
        # Previously explained callers also need a new note after a dependency changes.
        if old:
            from .insight import versions

            noted = {
                key[5:]
                for (key,) in db.execute(
                    "select signature from notes where project=? and signature like 'node:%'",
                    (project,),
                )
            }
            if noted:
                past = versions(old)
                present = versions({"nodes": nodes, "edges": edges})
                for n in nodes:
                    key = n["id"]
                    if (
                        key in noted
                        and past.get(key) != present[key]
                        and not n["secret"]
                    ):
                        db.execute(
                            """insert into queue(project,node,signature,ts) values(?,?,?,?)
                            on conflict(project,node) do update set signature=excluded.signature,ts=excluded.ts""",
                            (project, key, n["signature"], now),
                        )
        looping = cycles(edges)
        settle_nodes(db, project, nodes, looping)
        if old:
            agents = {n["id"]: n.get("by", {}).get("agent", "") for n in nodes}
            fresh = {n["id"] for n in nodes if suffix(n) in unread}
            for cycle in sorted(looping - cycles(old["edges"]) - fresh)[:5]:
                alert(
                    db,
                    project,
                    "New cycle",
                    "Now calls back into itself through other functions",
                    rev,
                    cycle,
                    agents[cycle],
                )
            if len(changed) >= 25:
                settle(db, project, "Large change")
                alert(
                    db,
                    project,
                    "Large change",
                    f"{len(changed)} changed functions",
                    rev,
                )
        snapshot(
            db,
            project,
            rev,
            draft,
            nodes,
            edges,
            errors,
            sorted(prior.keys() - keys),
            now,
            checksum,
            languages,
        )
        db.execute("insert or replace into stamps values(?,?)", (project, stamp))
    return changed


def facts_of(old, path):
    """The functions of one file from an earlier snapshot, without what that scan worked out."""
    keep = (
        "path",
        "name",
        "line",
        "end",
        "version",
        "shape",
        "calls",
        "dependencies",
        "depth",
        "technique",
        "complexity",
        "secret",
        "test",
    )
    return [
        {"id": f"{path}:{n['name']}", **{k: n[k] for k in keep}}
        for n in (old["nodes"] if old else [])
        if n["path"] == path
    ]


def snapshot(
    db,
    project,
    rev,
    draft,
    nodes,
    edges,
    errors,
    removed,
    ts,
    checksum,
    languages=FIRST,
):
    data = {
        "nodes": nodes,
        "edges": edges,
        "errors": errors,
        "removed": removed,
        "languages": languages,
    }
    body = zlib.compress(json.dumps(data, separators=(",", ":")).encode(), 3)
    db.execute(
        "insert into snapshots(project,ts,rev,draft,checksum,body) values(?,?,?,?,?,?)",
        (project, ts, rev, draft, checksum, body),
    )
