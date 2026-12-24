import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor

from . import agents, analyze, context, layers
from .changes import steps
from .store import (
    EVENTS,
    HOME,
    WAKE,
    alert,
    database,
    history,
    inventory,
    load,
    measure,
    projects,
    scan,
    settle,
)
from .telemetry import metrics, weekly

logger = logging.getLogger(__name__)
QUIET = float(os.getenv("CODEATLAS_QUIET", "30"))
TICK = 10
LIMITS = {
    "latency_ratio": 1.5,
    "throughput_ratio": 0.5,
    "error_rate": 0.1,
    "weekly": 90,
    "tokens": 100000,
    "silence": 900,
    "min_samples": 10,
    "slow_ms": 100,
}


def limits():
    path = HOME / "thresholds.json"
    return LIMITS | (json.loads(path.read_text()) if path.exists() else {})


def enrich(registry):
    """Persist deferred requests and discard superseded versions before inference."""
    with database() as db:
        full = analyze.used(db) >= analyze.CAP
        jobs = db.execute(
            "select project,node,signature,ts,asked from queue order by asked is null,ts limit 100"
        ).fetchall()
        if full and jobs:
            alert(db, "*", "Model cap", f"{analyze.CAP} background requests per 24h")
            if min(j[3] for j in jobs) < time.time() - 86400:
                alert(db, "*", "Notes overdue", "Waiting more than 24 hours")
            # What someone asked for never waits for the cap.
            jobs = [j for j in jobs if j[4]]
        else:
            settle(db, "*", "Model cap")
            settle(db, "*", "Notes overdue")
    from .insight import versions

    current = None
    for name, node, signature, ts, asked in jobs:
        if name != current:
            snap = load(name)
            nodes = {n["id"]: n for n in snap["nodes"]} if snap else {}
            stamps = versions(snap) if snap else {}
            current = name
        n = nodes.get(node)
        state = "The code is gone" if asked else ""
        if name in registry and (asked or (n and n["signature"] == signature)):
            notes = context.written(name, node)
            known = None if n else layers.evidence(name, node)
            token = analyze.unasked.set(not asked)
            try:
                if n and not analyze.ask(
                    name, registry[name], n, notes=notes, dependency=stamps[node]
                ):
                    return
                if known and not analyze.describe(name, node, known, notes):
                    return
                if n or known:
                    state = "done"
            except ValueError as exc:
                logger.info("%s: %s", name, exc)
                state = str(exc)
            except OSError as exc:
                logger.exception("Local analyzer unavailable")
                if not asked:
                    return
                state = f"Local analyzer unavailable: {exc}"
            finally:
                analyze.unasked.reset(token)
        with database() as db:
            if asked:
                context.finish(db, asked, state)
            db.execute(
                "delete from queue where project=? and node=? and ts=?",
                (name, node, ts),
            )


def slowest(current, previous):
    """The function whose p95 grew most, so a project-wide alert can point somewhere."""
    grown = {
        k: v["p95"] / previous[k]["p95"]
        for k, v in current.items()
        if k in previous and previous[k]["p95"]
    }
    return max(grown, key=grown.get, default=None)


def evaluate(name):
    hist = history(name)
    if not hist:
        return
    t = limits()
    sid, ts, rev, _ = hist[0]
    live = metrics(name, sid)
    current = live["summary"]
    with database() as db:

        def check(bad, kind, message, node=None):
            if not bad:
                settle(db, name, kind)
            elif not db.execute(
                "select 1 from alerts where project=? and kind=? and resolved is null",
                (name, kind),
            ).fetchone():
                alert(db, name, kind, message, rev, node)

        last = db.execute(
            "select max(ts) from spans where project=?", (name,)
        ).fetchone()[0]
        check(
            last and time.time() - last > t["silence"],
            "Telemetry silent",
            "No recent spans",
        )
        for (agent,) in db.execute(
            "select distinct agent from usage where project=? and ts>? and tokens>=?",
            (name, time.time() - 3600, t["tokens"]),
        ).fetchall():
            alert(db, name, "Token spike", agent, rev, agent=agent)
        if current["count"] < t["min_samples"]:
            return
        worst = max(live["nodes"], key=lambda k: live["nodes"][k]["errors"])
        check(
            current["errors"] / current["count"] >= t["error_rate"],
            "Error spike",
            "High failure rate over 5 minutes",
            worst,
        )
        if len(hist) > 1:
            before = metrics(name, hist[1][0], ts)
            prev = before["summary"]
            if prev["count"] >= t["min_samples"]:
                check(
                    current["p95"] > prev["p95"] * t["latency_ratio"],
                    "Latency regression",
                    "p95 increased after this revision",
                    slowest(live["nodes"], before["nodes"]),
                )
                if time.time() - ts >= 300:
                    check(
                        current["count"] < prev["count"] * t["throughput_ratio"],
                        "Throughput regression",
                        "Fewer completed calls",
                    )


def watch():
    """One Linux inotify descriptor, shared across all roots including nested projects."""
    import subprocess
    from pathlib import Path

    from inotify_simple import INotify, flags

    from .store import SKIP, git
    from .structure import LANG

    pool = ThreadPoolExecutor(max_workers=1)
    worker = None
    pending, registry, watched = {}, {}, {}
    poller = INotify()
    mask = (
        flags.CLOSE_WRITE
        | flags.MOVED_TO
        | flags.MOVED_FROM
        | flags.DELETE
        | flags.CREATE
    )
    last_check = last_registry = last_sync = last_tick = 0

    def register(name, root):
        dirs = set()
        reader = layers.reader(root)
        inv = inventory(root, dirs, reader.suffixes if reader else ())
        try:
            gitdir = Path(git(root, "rev-parse", "--absolute-git-dir").decode().strip())
            dirs.update([gitdir, gitdir / "refs/heads"])
            if (gitdir / "refs/heads").exists():
                dirs.update(p for p in (gitdir / "refs/heads").rglob("*") if p.is_dir())
        except subprocess.CalledProcessError:
            gitdir = None
        for folder in dirs:
            try:
                if folder.resolve() != folder or not folder.is_dir():
                    continue
                wd = poller.add_watch(folder, mask)
                watched.setdefault(wd, {})[name] = bool(
                    gitdir and folder.is_relative_to(gitdir)
                )
            except FileNotFoundError:
                continue
        return inv, reader

    while True:
        try:
            now = time.monotonic()
            if now - last_registry >= 30 or not registry:
                current = projects()
                if registry != current or now - last_sync > 900:
                    poller.close()
                    poller = INotify()
                    watched.clear()
                    for name in current:
                        pending.setdefault(name, now)
                    registry = current
                    last_sync = now
                last_registry = now
            while WAKE:
                pending[WAKE.pop()] = now
            for name, deadline in list(pending.items()):
                if deadline > time.monotonic():
                    continue
                del pending[name]
                if name not in registry:
                    continue
                root = registry[name]
                try:
                    agents.sync(registry)
                except (RuntimeError, OSError):
                    logger.exception("Agent attribution unavailable")
                try:
                    inv, reader = register(name, root)
                    scan(name, root, inv, reader)
                    layers.survey(name, root)
                    measure(name)
                    steps(name)
                    with database() as db:
                        settle(db, name, "Scan failed")
                        db.execute(
                            "insert or replace into health values(?,?,null)",
                            (name, time.time()),
                        )
                except Exception as exc:
                    logger.exception("Scan failed for %s", name)
                    pending[name] = time.monotonic() + 60
                    with database() as db:
                        db.execute(
                            "insert or replace into health values(?,?,?)",
                            (name, time.time(), str(exc)),
                        )
                        alert(db, name, "Scan failed", type(exc).__name__)
            if now - last_tick >= TICK:
                layers.tick(registry)
                last_tick = now
            if now - last_check >= 60:
                if analyze.CAP and (not worker or worker.done()):
                    if worker and worker.exception():
                        logger.error("Analyzer failed: %s", worker.exception())
                    worker = pool.submit(enrich, registry)
                for name in registry:
                    evaluate(name)
                with database() as db:
                    db.execute(
                        "delete from health where project not in (select value from json_each(?))",
                        (json.dumps(list(registry)),),
                    )
                    db.execute("update health set ts=?", (time.time(),))
                    near = [
                        vendor
                        for vendor, rate in weekly().items()
                        if rate and rate["percent"] >= limits()["weekly"]
                    ]
                    if not near:
                        settle(db, "*", "Weekly usage")
                    for vendor in near:
                        alert(db, "*", "Weekly usage", vendor)
                    db.execute(
                        "update alerts set resolved=? where resolved is null and ts<? and kind in (select value from json_each(?))",
                        (time.time(), time.time() - 86400, json.dumps(EVENTS)),
                    )
                    db.execute("delete from edits where ts<?", (time.time() - 2592000,))
                    db.execute("delete from spans where ts<?", (time.time() - 604800,))
                    db.execute(
                        "delete from alerts where ts<?", (time.time() - 2592000,)
                    )
                last_check = now
            for event in poller.read(timeout=2000):
                if event.mask & flags.Q_OVERFLOW:
                    last_sync = 0
                for name, git_event in watched.get(event.wd, {}).items():
                    if (
                        git_event
                        and event.name not in ("HEAD", "packed-refs")
                        and (
                            event.name.endswith(".lock")
                            or event.name
                            in ("index", "FETCH_HEAD", "ORIG_HEAD", "COMMIT_EDITMSG")
                        )
                    ):
                        continue
                    if (
                        not git_event
                        and event.name not in (".gitignore", ".codeatlasignore")
                        and not layers.cares(event.name)
                        and (
                            event.name.startswith(".")
                            or event.name in SKIP
                            or (
                                not event.mask & flags.ISDIR
                                and event.name.rsplit(".", 1)[-1] not in LANG
                            )
                        )
                    ):
                        continue
                    pending[name] = time.monotonic() + (0 if git_event else QUIET)
        except Exception:
            logger.exception("Monitor error")
            time.sleep(5)
