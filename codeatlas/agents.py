"""Work out which coding agent changed what, by reading T3's local history. Agents are never asked."""

import json
import sqlite3
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from .store import database, projects

T3 = Path.home() / ".t3/userdata/statev2.sqlite"
WEEK = 604800
NAMES = {
    "codex": "Codex",
    "claude": "Claude",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
    "gemini": "Gemini",
    "cursor": "Cursor",
}


def label(provider):
    """Fold provider instances such as codex-profile-2 into one agent name."""
    provider = provider or ""
    return next(
        (v for k, v in NAMES.items() if provider.lower().startswith(k)),
        provider[:40] or "Unknown",
    )


def seconds(stamp):
    return datetime.fromisoformat(stamp).timestamp() if stamp else None


def iso(ts):
    return datetime.fromtimestamp(ts, UTC).strftime("%Y-%m-%dT%H:%M:%S")


def sync(registry=None):
    """Copy new file edits and run windows from T3. Diffs and messages are never read."""
    if not T3.exists():
        return
    registry = registry or projects()
    now = time.time()
    with database() as db:
        last = (
            db.execute("select max(ts) from touches").fetchone()[0] or now - 30 * 86400
        )
    since = iso(last - 600)
    con = sqlite3.connect(T3.as_uri() + "?mode=ro", uri=True, timeout=5)
    try:
        threads = {
            t: (title, worktree, root)
            for t, title, worktree, root in con.execute(
                """select t.thread_id,t.title,json_extract(t.payload_json,'$.worktreePath'),p.workspace_root
                from orchestration_v2_projection_threads t
                left join projection_projects p using(project_id) where t.updated_at>?""",
                (since,),
            )
        }
        runs = con.execute(
            """select run_id,thread_id,provider_instance_id,
            coalesce(json_extract(payload_json,'$.startedAt'),requested_at),completed_at
            from orchestration_v2_projection_runs where completed_at is null or completed_at>?""",
            (since,),
        ).fetchall()
        providers = {r[0]: r[2] for r in runs}
        edits = []
        for thread in threads:
            edits += con.execute(
                """select turn_item_id,thread_id,run_id,updated_at,
                json_extract(payload_json,'$.nativeItemRef.driver'),
                json_extract(payload_json,'$.fileName'),json_extract(payload_json,'$.changes')
                from orchestration_v2_projection_turn_items
                where thread_id=? and type='file_change' and status='completed' and updated_at>?""",
                (thread, since),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        # T3 owns this schema. Attribution degrades to "unknown" rather than stopping scans.
        raise RuntimeError(f"T3 history unreadable: {exc}") from exc
    finally:
        con.close()
    rows = []
    for item, thread, run, stamp, driver, name, changes in edits:
        title, worktree, home = threads[thread]
        paths = {c["path"] for c in json.loads(changes or "[]") if c.get("path")}
        if name:
            paths.add(name)
        for path in paths:
            path = Path(path)
            if not path.is_absolute():
                path = Path(worktree or home or "/") / path
            for project, root in registry.items():
                rel, away = None, 0
                if path.is_relative_to(root):
                    rel = path.relative_to(root)
                elif (
                    worktree
                    and home
                    and Path(home).resolve() == root
                    and path.is_relative_to(worktree)
                ):
                    rel, away = path.relative_to(worktree), 1
                if rel:
                    rows.append(
                        (
                            f"{item}|{project}|{rel}",
                            project,
                            str(rel),
                            seconds(stamp),
                            label(providers.get(run) or driver),
                            title,
                            away,
                        )
                    )
    windows = [
        (run, project, label(provider), threads[thread][0], seconds(a), seconds(b))
        for run, thread, provider, a, b in runs
        if thread in threads and threads[thread][2]
        for project, root in registry.items()
        # A run in its own worktree cannot have edited the main checkout.
        if Path(threads[thread][2]).resolve() == root and not threads[thread][1]
    ]
    with database() as db:
        db.executemany("insert or ignore into touches values(?,?,?,?,?,?,?)", rows)
        db.executemany("insert or replace into runs values(?,?,?,?,?,?)", windows)
        db.execute("delete from touches where ts<?", (now - 60 * 86400,))
        db.execute("delete from runs where ended<?", (now - 60 * 86400,))


def attribution(db, project, since, now):
    """Return a lookup from path to the agent behind a change seen between two scans.

    A recorded edit is certain. Shell edits leave no record, so they are credited to an agent only
    when it was the single one running in the project, and are marked as inferred.
    """
    touches = {}
    for path, ts, agent, thread in db.execute(
        "select path,ts,agent,thread from touches where project=? and ts<=? and (ts>=? or (away=1 and ts>=?)) order by ts",
        (project, now, since - 5, now - WEEK),
    ):
        touches[path] = {"agent": agent, "thread": thread, "ts": ts, "sure": True}
    active = db.execute(
        "select agent,thread from runs where project=? and started<=? and (ended is null or ended>=?) order by started",
        (project, now, since),
    ).fetchall()
    guess = None
    if len({a for a, _ in active}) == 1:
        guess = {"agent": active[-1][0], "thread": active[-1][1], "sure": False}

    def find(path):
        return touches.get(path) or (dict(guess, ts=now) if guess else None)

    return find


def last_touch(db, project, until=None):
    """The last recorded edit of each file. It covers changes older than CodeAtlas itself."""
    return {
        path: {"agent": agent, "thread": thread, "ts": ts, "sure": True, "file": True}
        for path, ts, agent, thread in db.execute(
            "select path,ts,agent,thread from touches where project=? and ts<=? order by ts",
            (project, until or time.time()),
        )
    }


def footprint(db, project, now=None):
    """Per agent, how often its changes were reworked or tripped an alert in the last week."""
    now = now or time.time()
    history = defaultdict(list)
    for node, agent, ts in db.execute(
        "select node,agent,ts from edits where project=? and ts>? order by ts",
        (project, now - WEEK),
    ):
        history[node].append((agent, ts))
    result = defaultdict(lambda: {"edits": 0, "nodes": 0, "reworked": 0, "alerts": 0})
    for changes in history.values():
        for i, (agent, _) in enumerate(changes):
            result[agent]["edits"] += 1
            result[agent]["reworked"] += i + 1 < len(changes)
        for agent in {a for a, _ in changes}:
            result[agent]["nodes"] += 1
    for agent, count in db.execute(
        "select agent,count(*) from alerts where project=? and ts>? and agent!='' group by agent",
        (project, now - WEEK),
    ):
        result[agent]["alerts"] = count
    return result
