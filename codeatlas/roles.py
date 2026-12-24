"""Give each function a role for its shape and icon, and suggest splits for crowded boxes."""

import re
from collections import defaultdict
from functools import lru_cache

CROWDED = 30
STORAGE = re.compile(
    r"(?i)^(sqlite3?|psycopg2?|asyncpg|sqlalchemy|pymongo|redis|mysql|boto3|peewee)\b"
    r"|(^|\.)(execute|executemany|executescript|fetchone|fetchall|commit|insertOne|insertMany|updateOne|findOne|"
    r"write_text|write_bytes|writeFile|writeFileSync|setItem|bulk_create)$"
)
NETWORK = re.compile(
    r"(?i)^(requests|httpx|aiohttp|urllib|socket|paramiko|smtplib|websockets?|axios|http\.client|grpc)\b"
    r"|(^|\.)(urlopen|fetch|XMLHttpRequest|sendBeacon)$|^(curl|wget|ssh|scp|rsync)$|^net/http"
)
SCHEDULE = re.compile(
    r"(?i)(^|\.)(setInterval|crontab|add_job|apscheduler|call_later|run_repeating)$|cron|schedule"
)
CONFIG = re.compile(
    r"(?i)(^|[/_.])(config|settings|options|preferences|conf|env)([/_.]|$)"
)


def classify(node, called, calling):
    """Return (shape, icon). These are name-based hints, not proof of what the code does."""
    uses = node["dependencies"] + node["calls"]
    leaf = node["name"].split(".")[-1]
    storage = any(STORAGE.search(u) for u in uses)
    network = any(NETWORK.search(u) for u in uses)
    entry = not node["test"] and not called and (calling or leaf in ("main", "run"))
    shape = (
        "cylinder" if storage else "hexagon" if network else "pill" if entry else "box"
    )
    icon = (
        "secret"
        if node["secret"]
        else "test"
        if node["test"]
        else "storage"
        if storage
        else "network"
        if network
        else "schedule"
        if SCHEDULE.search(leaf)
        else "config"
        if CONFIG.search(node["path"]) or CONFIG.search(leaf)
        else "entry"
        if entry
        else "function"
    )
    return shape, icon


# What a function does to whatever calls it, by the calls it makes and then by its name.
ACTS = [
    (re.compile(calls), re.compile(names), word)
    for word, calls, names in (
        (
            "spawns",
            r"(^|\.)(Popen|spawn|spawnSync|execFile|fork|create_subprocess_\w+)$|^subprocess\.\w+$|^exec\.Command$",
            r"^(spawn|launch|fork)",
        ),
        (
            "listens",
            r"(^|\.)(listen|serve_forever|ListenAndServe|make_server|run_app)$",
            r"^(listen|serve)($|_|[A-Z])",
        ),
        (
            "sends",
            r"(^|\.)(sendall|sendto|sendMail|sendmail|publish|sendBeacon|postMessage)$|^requests\.(post|put|patch)$",
            r"^(send|post|publish|notify|emit|push|upload)($|_|[A-Z])",
        ),
        (
            "writes",
            r"(^|\.)(write_text|write_bytes|writeFile|writeFileSync|executemany|insertOne|insertMany|updateOne|bulk_create|commit|setItem)$",
            r"^(write|save|store|insert|persist|dump|log)($|_|[A-Z])",
        ),
        (
            "deletes",
            r"(^|\.)(unlink|rmtree|deleteOne|deleteMany)$",
            r"^(delete|remove|drop|clear)($|_|[A-Z])",
        ),
        (
            "fetches",
            r"(^|\.)(urlopen|fetch|XMLHttpRequest)$|^requests\.get$|^httpx\.get$|^axios(\.get)?$",
            r"^(fetch|download)($|_|[A-Z])",
        ),
        (
            "loads",
            r"^json\.loads?$|(^|\.)(preload|import_module)$",
            r"^(load|import)($|_|[A-Z])",
        ),
        (
            "reads",
            r"(^|\.)(read_text|read_bytes|readFile|readFileSync|fetchone|fetchall|findOne|getItem)$",
            r"^(read|get|query|find|list)($|_|[A-Z])",
        ),
    )
]


def action(node):
    """One word for what a call to this function does, or an empty string when the code does not say."""
    leaf = node["name"].split(".")[-1]
    if leaf in ("__init__", "constructor", "_init", "__new__"):
        return "creates"
    plain = leaf.lstrip("_")
    for _, names, word in ACTS:
        if names.search(plain):
            return word
    # A large function does many things, and one of its calls does not speak for it.
    for calls, _, word in ACTS if len(node["calls"]) <= 8 else ():
        if any(calls.search(c) for c in node["calls"]):
            return word
    return ""


def communities(ids, edges):
    """Group functions by who calls whom. Repeated runs on the same code give the same groups."""
    links = defaultdict(lambda: defaultdict(int))
    for a, b in edges:
        if a != b:
            links[a][b] += 1
            links[b][a] += 1
    degree = {i: sum(links[i].values()) for i in ids}
    total = sum(degree.values())
    home = {i: i for i in ids}
    weight = dict(degree)
    for _ in range(20):
        moved = False
        for i in sorted(ids, key=lambda i: (degree[i], i)):
            if not degree[i]:
                continue
            near = defaultdict(int)
            for j, w in links[i].items():
                near[home[j]] += w
            weight[home[i]] -= degree[i]
            best = max(
                sorted({*near, home[i]}),
                key=lambda c: near[c] - weight[c] * degree[i] / total,
            )
            moved |= best != home[i]
            home[i] = best
            weight[best] += degree[i]
        if not moved:
            break
    # Moving single functions stops at small clusters, so join clusters while that still helps.
    between = defaultdict(lambda: defaultdict(int))
    for a, near in links.items():
        for b, w in near.items():
            if home[a] != home[b]:
                between[home[a]][home[b]] += w
    while total:
        gain, a, b = max(
            (
                (w - weight[a] * weight[b] / total, a, b)
                for a, near in between.items()
                for b, w in near.items()
            ),
            default=(0, "", ""),
        )
        if gain <= 0:
            break
        weight[a] += weight.pop(b)
        for c, w in between.pop(b).items():
            del between[c][b]
            if c != a:
                between[a][c] += w
                between[c][a] += w
        home = {i: a if h == b else h for i, h in home.items()}
    groups = defaultdict(list)
    for i in ids:
        groups[home[i]].append(i)
    return [
        (max(g, key=lambda i: (degree[i], i)), g)
        for g in groups.values()
        if len(g) >= 4
    ]


def split(project, snap):
    return suggest(project, snap["id"], Snapshot(snap))


class Snapshot:
    """Carry a snapshot into the cache without making it part of the key."""

    def __init__(self, snap):
        self.snap = snap

    def __eq__(self, other):
        return True

    def __hash__(self):
        return 0


@lru_cache(maxsize=64)
def suggest(project, sid, holder):
    """Propose groups for files and classes with too many functions. The user decides."""
    snap, holder.snap = holder.snap, None
    boxes = defaultdict(list)
    names = {n["id"]: n["name"] for n in snap["nodes"]}
    for n in snap["nodes"]:
        scope = n["name"].rpartition(".")[0]
        while scope and f"{n['path']}:{scope}" in names:
            scope = scope.rpartition(".")[0]
        boxes[f"{n['path']}:{scope}" if scope else n["path"]].append(n["id"])
    place = {i: box for box, ids in boxes.items() for i in ids}
    inside = defaultdict(list)
    for a, b in snap["edges"]:
        if place.get(a) and place.get(a) == place.get(b):
            inside[place[a]].append((a, b))
    found = {}
    for box, ids in boxes.items():
        if len(ids) < CROWDED:
            continue
        groups = communities(ids, inside[box])
        if len(groups) > 1:
            groups.sort(key=lambda g: (-len(g[1]), g[0]))
            found[box] = [
                {"name": names[hub].split(".")[-1], "nodes": nodes}
                for hub, nodes in groups[:12]
            ]
    return found
