"""Local OTLP/HTTP ingestion. Only retain the numeric fields used by the dashboard."""

import json
import math
import time
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from statistics import median

from .store import HOME, database, load


def attrs(items):
    return {i["key"]: next(iter(i["value"].values()), None) for i in items}


def ingest(payload):
    rows = []
    usage = []
    missed = 0
    now = time.time()
    for batch in payload.get("resourceSpans", []):
        meta = attrs(batch.get("resource", {}).get("attributes", []))
        project = meta.get("codeatlas.project") or meta.get("service.name")
        snap = load(project)
        if not snap:
            raise ValueError("Unknown project. Set service.name to a T3 project title.")
        names = defaultdict(set)
        for n in snap["nodes"]:
            for key in (n["id"], n["name"], n["name"].split(".")[-1]):
                names[key].add(n["id"])
        for scope in batch.get("scopeSpans", []):
            for span in scope.get("spans", []):
                a = attrs(span.get("attributes", []))
                if "codeatlas.tokens" in a:
                    usage.append(
                        (
                            now,
                            project,
                            str(a.get("agent.name", "unknown"))[:64],
                            str(a.get("codeatlas.module", "unattributed"))[:200],
                            int(a["codeatlas.tokens"]),
                            str(a.get("session.id", ""))[:100],
                            int(a.get("codeatlas.context", 0)),
                        )
                    )
                    continue
                key = (
                    a.get("codeatlas.node")
                    or a.get("code.function.name")
                    or span["name"]
                )
                if len(names[key]) != 1:
                    missed += 1
                    continue
                start, end = (
                    int(span["startTimeUnixNano"]),
                    int(span["endTimeUnixNano"]),
                )
                if end < start:
                    raise ValueError("negative duration")
                if end / 1e9 < snap["ts"] or end / 1e9 > now + 60:
                    missed += 1
                    continue
                dwell = (
                    float(a["codeatlas.dwell_ms"])
                    if "codeatlas.dwell_ms" in a
                    else None
                )
                size = (
                    float(a["codeatlas.input_size"])
                    if "codeatlas.input_size" in a
                    else None
                )
                rows.append(
                    (
                        project,
                        end / 1e9,
                        snap["id"],
                        span["traceId"],
                        span["spanId"],
                        span.get("parentSpanId", ""),
                        next(iter(names[key])),
                        (end - start) / 1e6,
                        dwell,
                        int(
                            span.get("status", {}).get("code")
                            in (2, "STATUS_CODE_ERROR")
                        ),
                        size,
                    )
                )
    with database() as db:
        db.executemany("insert into spans values(?,?,?,?,?,?,?,?,?,?,?)", rows)
        db.executemany("insert into usage values(?,?,?,?,?,?,?)", usage)
    return missed


def summarize(rows):
    times = sorted(r[4] for r in rows)
    dwell = [r[5] for r in rows if r[5] is not None]
    return {
        "count": len(times),
        "p95": times[math.ceil(0.95 * len(times)) - 1] if times else None,
        "total": sum(times),
        "errors": sum(r[6] for r in rows),
        "dwell": sum(dwell) / len(dwell) if dwell else None,
    }


def growth(rows):
    # Compare observed medians only when each endpoint has repeated measurements.
    sizes = defaultdict(list)
    for r in rows:
        if r[8] and r[8] > 0 and r[4] > 0:
            sizes[r[8]].append(r[4])
    keys = sorted(k for k, v in sizes.items() if len(v) >= 5)
    if len(keys) >= 2 and keys[-1] >= 2 * keys[0]:
        return round(
            math.log(
                median(sizes[keys[-1]]) / median(sizes[keys[0]]), keys[-1] / keys[0]
            ),
            2,
        )


def metrics(project, sid, until=None):
    now = until or time.time()
    with database() as db:
        rows = db.execute(
            "select trace,span,parent,node,ms,dwell,error,ts,size from spans where project=? and snapshot=? and ts between ? and ? order by ts",
            (project, sid, now - 300, now),
        ).fetchall()
        agents = db.execute(
            'select agent,module,sum(tokens),count(distinct nullif(session,"")),max(context) from usage where project=? and ts between ? and ? group by agent,module order by 3 desc limit 50',
            (project, now - 604800, now),
        ).fetchall()
    by_node, by_edge = defaultdict(list), defaultdict(list)
    ids = {(r[0], r[1]): r for r in rows}
    bins = [[] for _ in range(30)]
    stacks = defaultdict(float)
    children = defaultdict(float)
    for r in rows:
        by_node[r[3]].append(r)
        parent = ids.get((r[0], r[2]))
        if parent:
            by_edge[(parent[3], r[3])].append(r)
            children[(r[0], r[2])] += r[4]
        bins[min(29, int((r[7] - now + 300) / 10))].append(r)
    for r in rows:
        path = [r[3]]
        parent = ids.get((r[0], r[2]))
        while parent and len(path) < 30:
            path.append(parent[3])
            parent = ids.get((parent[0], parent[2]))
        stacks[tuple(reversed(path))] += max(0, r[4] - children[(r[0], r[1])])
    return {
        "summary": summarize(rows),
        "series": [summarize(b) for b in bins],
        "nodes": {k: dict(summarize(v), growth=growth(v)) for k, v in by_node.items()},
        "edges": [[a, b, summarize(v)] for (a, b), v in by_edge.items()],
        "stacks": sorted(stacks.items(), key=lambda item: -item[1])[:100],
        "agents": agents,
    }


@lru_cache(maxsize=32)
def rate_file(path, mtime):
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 1500000))
        for line in reversed(f.readlines()):
            if len(line) > 20000 or b"token_count" not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if (
                event.get("type") != "event_msg"
                or event.get("payload", {}).get("type") != "token_count"
            ):
                continue
            limits = event["payload"].get("rate_limits") or {}
            if limits.get("limit_id") not in ("codex", None):
                continue
            for window in ("primary", "secondary"):
                data = limits.get(window) or {}
                if data.get("window_minutes") == 10080:
                    return {
                        "percent": data["used_percent"],
                        "reset": data.get("resets_at"),
                        "at": event.get("timestamp"),
                    }


def weekly():
    data = {}
    for name, home in [
        ("Codex", ".codex"),
        ("Codex 2", ".local/share/chatgpt-profiles/second/codex"),
    ]:
        folder = Path.home() / home / "sessions"
        files = sorted(
            folder.glob("*/*/*/*.jsonl"), key=lambda f: f.stat().st_mtime, reverse=True
        )
        data[name] = None
        for path in files[:10]:
            hit = rate_file(path, path.stat().st_mtime_ns)
            if hit and (hit["reset"] or 0) > time.time():
                data[name] = hit
                break
    file = HOME / "claude.json"
    data["Claude"] = json.loads(file.read_text()) if file.exists() else None
    if data["Claude"] and data["Claude"]["reset"] <= time.time():
        data["Claude"] = None
    return data
