"""Model inputs, dependency fingerprints and a persistent, versioned answer cache."""

import contextlib
import json
import math
import threading
import time
from collections import defaultdict

from . import store
from .structure import digest

# Serialize cache misses, including requests arriving from two open dashboards.
generating = threading.RLock()


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True, ensure_ascii=False))


def versions(snap):
    """Hash the call graph bottom up. Collapse cycles first, without recursion."""
    nodes = {n["id"]: n for n in snap["nodes"]}
    forward, backward = defaultdict(list), defaultdict(list)
    for a, b in snap["edges"]:
        if a in nodes and b in nodes:
            forward[a].append(b)
            backward[b].append(a)
    seen, order = set(), []
    for start in nodes:
        todo = [(start, False)]
        while todo:
            node, done = todo.pop()
            if done:
                order.append(node)
            elif node not in seen:
                seen.add(node)
                todo.append((node, True))
                todo.extend((child, False) for child in forward[node])
    group, blocks = {}, []
    for start in reversed(order):
        if start in group:
            continue
        block, todo = [], [start]
        while todo:
            node = todo.pop()
            if node in group:
                continue
            group[node] = len(blocks)
            block.append(node)
            todo.extend(backward[node])
        blocks.append(sorted(block))
    result = {}
    for block in reversed(blocks):
        stamp = fingerprint(
            [
                (
                    key,
                    nodes[key]["version"],
                    nodes[key].get("dependencies"),
                    sorted((child, result.get(child)) for child in forward[key]),
                )
                for key in block
            ]
        )
        for key in block:
            result[key] = fingerprint([key, stamp])
    return result


def note_versions(project, snap):
    """Use the same fingerprint for interactive notes, background work and review."""
    context = defaultdict(list)
    with store.database() as db:
        for node, author, body in db.execute(
            "select node,author,body from context where project=? and undone is null and body!='' order by id",
            (project,),
        ):
            context[node].append(
                {"from": author or "the owner of the project", "note": body}
            )
    return {
        key: fingerprint([stamp, context[key]]) for key, stamp in versions(snap).items()
    }


def cached(project, kind, stamp):
    with store.database() as db:
        row = db.execute(
            "select body,ts from generated where project=? and kind=? and stamp=?",
            (project, kind, stamp),
        ).fetchone()
    if row:
        return json.loads(row[0]), row[1]


def save(project, kind, stamp, body):
    now = time.time()
    with store.database() as db:
        db.execute(
            "insert or replace into generated values(?,?,?,?,?)",
            (project, kind, stamp, json.dumps(body), now),
        )
    return body, now


def limit_error():
    return ValueError("Local model requests are disabled by CODEATLAS_CALLS.")


def answer(project, kind, stamp, prompt, fields):
    from . import analyze

    # A saved answer never waits for one that is being written.
    hit = cached(project, kind, stamp)
    if hit:
        return hit
    with generating:
        hit = cached(project, kind, stamp)
        if hit:
            return hit
        value = analyze.complete(project, analyze.RULES + prompt, fields)
        if value is None:
            raise limit_error()
        if any(not value[k].strip() for k in fields):
            raise ValueError("The local model returned empty text")
        return save(project, kind, stamp, value)


def groups(ids, top):
    """Keep directories and files together, splitting very large families by symbol."""
    if not ids:
        return []
    n = min(len(ids), max(5 if top else 2, min(9, math.ceil(len(ids) ** 0.4))))
    buckets = [sorted(ids)]
    while len(buckets) < n:
        largest = max(buckets, key=len)
        mid = len(largest) // 2

        def cost(i, largest=largest, mid=mid):
            a, b = [v.split(":")[0] for v in largest[i - 1 : i + 1]]
            return abs(i - mid) / len(largest) + (
                1 if a == b else 0.2 if a.split("/")[0] == b.split("/")[0] else 0
            )

        cut = min(
            range(max(1, mid // 2), min(len(largest), mid + mid // 2 + 1)), key=cost
        )
        i = buckets.index(largest)
        buckets[i : i + 1] = [largest[:cut], largest[cut:]]
    return buckets


def sketch(project, snap, path):
    """One level per request. The client never supplies model inputs or arbitrary code."""
    ids = [n["id"] for n in snap["nodes"]]
    if not isinstance(path, list) or len(path) > 40:
        raise ValueError("Invalid block path")
    for depth, index in enumerate(path):
        level = groups(ids, depth == 0)
        if type(index) is not int or not 0 <= index < len(level) or len(ids) <= 1:
            raise ValueError("Block changed. Reopen the sketch.")
        ids = level[index]
    parts = groups(ids, not path)
    stamps = versions(snap)
    keys = [fingerprint([stamps[k] for k in part]) for part in parts]
    names = [cached(project, "block", key) for key in keys]
    # Saved names never wait for a level that is being named.
    with contextlib.nullcontext() if all(names) else generating:
        names = [
            name or cached(project, "block", keys[i]) for i, name in enumerate(names)
        ]
        missing = {
            f"group{i}": [key[-100:] for key in part[:: max(1, len(part) // 8)][:8]]
            for i, part in enumerate(parts)
            if not names[i]
        }
        if missing:
            from . import analyze

            result = analyze.complete(
                project,
                analyze.RULES
                + "Name each group by its purpose in plain English. Use 1 to 4 words per group. "
                "Return JSON with the same keys and a short name as each value. File and function names: "
                + json.dumps(missing),
                tuple(missing),
            )
            if result is None:
                raise limit_error()
            for field in missing:
                i = int(field[5:])
                name = result[field].strip()[:64]
                if not name:
                    raise ValueError("The local model returned an empty group name")
                names[i] = save(project, "block", keys[i], name)
    return [
        {"name": name, "ts": ts, "ids": part, "path": [*path, i]}
        for i, (part, (name, ts)) in enumerate(zip(parts, names, strict=True))
    ]


def trivial(n):
    return (
        n["end"] - n["line"] < 4
        and not n["depth"]
        and len(n["calls"]) <= 1
        and n["technique"] == "Sequential"
    )


# Pictures, sounds and settings say what they are by themselves.
PLAIN = {"image", "audio", "video", "font", "model"}
PLAIN |= {"material", "page", "data", "config"}


def simple(snap, parts=()):
    """Everything too small to need an explanation: simple functions, plain assets, and
    boxes that hold nothing else and at most two of those functions."""
    found, code, assets = set(), defaultdict(list), defaultdict(list)

    def around(path, held, plain):
        while path:
            held[path].append(plain)
            path = path.rpartition("/")[0]

    for n in snap["nodes"]:
        plain = not n["secret"] and trivial(n)
        if plain:
            found.add(n["id"])
        around(n["path"], code, plain)
    for part in parts:
        plain = part["kind"] in PLAIN
        if plain:
            found.add(part["id"])
        around((part.get("path") or "").rpartition("/")[0], assets, plain)
    for box in code.keys() | assets.keys():
        if len(code[box]) <= 2 and all(code[box]) and all(assets[box]):
            found.add(box)
    return found


def explain(project, snap, node, force, members=None):
    from . import analyze, context, layers

    index = {n["id"]: n for n in snap["nodes"]}
    fn = index.get(node)
    if fn and fn["secret"]:
        raise ValueError("Sensitive function excluded from model requests")
    stamps = versions(snap)
    if fn:
        notes = context.written(project, node)
        stamp = fingerprint([stamps[node], notes])
        with store.database() as db:
            existing = context.current(db, project, node)
        if existing and existing[0] == stamp:
            return json.loads(existing[2])
        hit = cached(project, "function", stamp)
        if hit:
            return hit[0]
        if trivial(fn) and not force:
            return {"skipped": True}
        note = analyze.ask(
            project, store.projects()[project], fn, notes=notes, dependency=stamps[node]
        )
        if not note:
            raise limit_error()
        return note
    parts = layers.drawn(project)["nodes"]
    ids = sorted({i for i in members or [] if i in index})
    if ids:
        evidence = {"functions": ids[:60], "count": len(ids)}
        stamp = fingerprint([node, [stamps[i] for i in ids]])
    else:
        if node.startswith("@"):
            evidence = layers.evidence(project, node)
        else:
            held = [
                [p["name"], p["kind"]]
                for p in parts
                if (p.get("path") or "").startswith(node + "/")
            ]
            evidence = held and {"folder": node, "holds": sorted(held)[:60]}
        if not evidence:
            raise ValueError("No scanned code or adapter evidence for this box")
        stamp = fingerprint([node, evidence])
    if (
        not force
        and not cached(project, "explain", stamp)
        and node in simple(snap, parts)
    ):
        return {"skipped": True}
    return answer(
        project,
        "explain",
        stamp,
        "In under 45 plain English words explain what this component is and does. "
        "Return JSON with explanation and confidence. Evidence: "
        + json.dumps(evidence)[:9000],
        ("explanation", "confidence"),
    )[0]
