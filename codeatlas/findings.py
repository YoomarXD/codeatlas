"""One feedback policy for scanner alerts, visual judgements, notifications and MCP."""

import json
import subprocess
import time
from collections import Counter

from . import agents, insight, layers, roles, store, telemetry
from .structure import SECRET, digest

SECRET_RULE = "Possible secret"
OPEN = "resolved is null and dismissed is null"
FIELDS = ["id", "ts", "project", "kind", "message", "revision", "node", "agent"]


def sharing(project):
    """Local evidence only. Do not contact a remote or save its URL."""
    root = store.projects().get(project)
    if not root:
        return "unknown"
    try:
        remotes = store.git(root, "remote", "-v")
        refs = store.git(
            root, "for-each-ref", "--format=%(refname) %(objectname)", "refs/remotes"
        )
        return digest((remotes + refs).hex()) if remotes or refs else ""
    except (OSError, subprocess.CalledProcessError):
        return "unknown" if (root / ".git").exists() else ""


def alerts(db, project=None):
    where, args = (" and project in (?, '*')", (project,)) if project else ("", ())
    return [
        dict(zip(FIELDS, row, strict=True))
        for row in db.execute(
            f"select rowid,ts,project,kind,message,revision,node,agent from alerts where {OPEN}{where} order by ts desc",
            args,
        )
    ]


def guesses(project, snap, live):
    from .monitor import limits

    slow = limits()["slow_ms"]
    callers = Counter(b for a, b in snap["edges"] if a != b)
    with store.database() as db:
        touched = agents.last_touch(db, project)

    def found(kind, node, message):
        return {
            "kind": kind,
            "node": node,
            "message": message,
            "project": project,
            "id": kind + "|" + node,
        }

    for n in snap["nodes"]:
        node = n["id"]
        if callers[node] >= 5 or len(n.get("changes", [])) >= 3:
            yield found("Hot spot", node, "Frequently rewritten or widely called")
        if not n["test"] and not callers[node]:
            yield found("Uncalled", node, "No incoming static calls")
        by = n.get("by") or touched.get(n["path"])
        if by and by["agent"]:
            yield found("Attribution", node, by["agent"])
        if live["nodes"].get(node, {}).get("p95", 0) > slow:
            yield found("Slow function", node, "Above the p95 limit")
    for node in insight.simple(snap, layers.drawn(project)["nodes"]):
        yield found("Skip explanation", node, "Looks simple")
    for node in roles.split(project, snap):
        yield found("Suggested split", node, "Crowded structure")


class Policy:
    def __init__(self, db, project, snap=None):
        self.project = project
        self.rules = [
            dict(
                zip(
                    [
                        "id",
                        "project",
                        "kind",
                        "node",
                        "identity",
                        "pattern",
                        "scope",
                        "reason",
                        "note",
                        "ts",
                        "sharing",
                    ],
                    r,
                    strict=True,
                )
            )
            for r in db.execute(
                "select * from feedback where project in (?,'*') or scope='private' order by id desc",
                (project,),
            )
        ]
        self.snap = snap or (store.load(project) if self.rules else None)
        self.nodes = {n["id"]: n for n in (self.snap or {}).get("nodes", [])}
        self.shared = (
            sharing(project)
            if any(
                r["scope"] == "private" or r["kind"] == SECRET_RULE for r in self.rules
            )
            else ""
        )
        for r in self.rules:
            if r["kind"] == SECRET_RULE:
                r["guards"] = json.loads(r["sharing"])
        self.small = len(self.nodes) <= 100
        self.rules = [
            r
            for r in self.rules
            if r["scope"] != "private" or self.small or not self.shared
        ]

    def identity(self, f):
        n = self.nodes.get(f["node"], {})
        if isinstance(f["id"], int):
            return insight.fingerprint([f["project"], f["id"], f["ts"]])
        return insight.fingerprint([f["id"], n.get("version"), f["message"]])

    def pattern(self, f):
        n = self.nodes.get(f["node"], {})
        if f["kind"] == SECRET_RULE:
            return n.get("version") or ""
        return (
            insight.fingerprint([n["signature"], f["message"]])
            if n.get("signature")
            else ""
        )

    def match(self, f):
        for rule in self.rules:
            if rule["kind"] != f["kind"]:
                continue
            if f["project"] == "*" and rule["project"] != "*":
                continue
            if f["kind"] == SECRET_RULE:
                # A broad rule remembers each original version separately. New or
                # changed secrets and changes in sharing are always surfaced.
                guard = rule["guards"].get(self.project)
                if (
                    not guard
                    or self.shared == "unknown"
                    or guard["shared"] != self.shared
                ):
                    continue
                if guard["versions"].get(f["node"]) != self.pattern(f):
                    continue
            if rule["scope"] != "finding" or self.identity(f) == rule["identity"]:
                return rule
            # Suppress repeated false positives with the same structural evidence.
            # An exception for a real problem never feeds the checker.
            if (
                rule["reason"] == "wrong"
                and rule["pattern"]
                and self.pattern(f) == rule["pattern"]
            ):
                return rule
        return None


def visible(db):
    """The same open set drives the bell, Grafana and desktop notifications."""
    policies = {}
    for f in alerts(db):
        project = f["project"]
        if project not in policies:
            policies[project] = Policy(db, project)
        if not policies[project].match(f):
            yield f


def catalog(project, live=None, full=False):
    with store.database() as db:
        policy = Policy(db, project)
        rows = alerts(db, project)
    snap = policy.snap or (store.load(project) if full else None)
    if snap and (full or policy.rules):
        rows.extend(
            guesses(project, snap, live or telemetry.metrics(project, snap["id"]))
        )
    shown, muted = [], []
    for f in rows:
        rule = policy.match(f)
        if rule:
            muted.append(dict(f, feedback=rule["id"], reason=rule["reason"]))
        elif full or isinstance(f["id"], int):
            shown.append(f)
    rules = [
        {k: r[k] for k in ("id", "kind", "node", "scope", "reason", "note", "project")}
        for r in policy.rules
    ]
    return shown, muted, rules


def mute(project, args):
    scope, reason = args.get("scope", "finding"), args.get("reason")
    note = str(args.get("note") or "").strip()
    if scope not in ("finding", "project", "private") or reason not in (
        "wrong",
        "irrelevant",
    ):
        raise ValueError("Choose a reason and scope")
    if len(note) > 500 or SECRET.search(note):
        raise ValueError("Use a note of at most 500 characters without secrets")
    rows, _, _ = catalog(project, full=True)
    f = next((r for r in rows if str(r["id"]) == str(args["id"])), None)
    if not f:
        raise ValueError("This finding is no longer active")
    snap = store.load(project)
    if f["project"] == "*" and scope != "finding":
        raise ValueError(
            "This warning belongs to all projects. Choose only this finding."
        )
    with store.database() as db:
        policy = Policy(db, project, snap)
        shared = sharing(project)
        if scope == "private" and shared and not policy.small:
            raise ValueError("This project has a remote and more than 100 functions")
        if f["kind"] == SECRET_RULE and (not policy.pattern(f) or shared == "unknown"):
            raise ValueError("Cannot verify this secret or sharing state")
        guards = {}
        if f["kind"] == SECRET_RULE:
            # Only currently known credentials can be excepted. No secret text,
            # repo URLs or source are copied into feedback.
            for name in store.projects() if scope == "private" else [project]:
                sample = snap if name == project else store.load(name)
                if not sample:
                    continue
                versions = {
                    n["id"]: n["version"] for n in sample["nodes"] if n["secret"]
                }
                if versions:
                    guards[name] = {
                        "shared": shared if name == project else sharing(name),
                        "versions": versions,
                    }
        return db.execute(
            """insert into feedback(project,kind,node,identity,pattern,scope,reason,note,ts,sharing)
            values(?,?,?,?,?,?,?,?,?,?)""",
            (
                f["project"],
                f["kind"],
                f["node"],
                policy.identity(f),
                policy.pattern(f),
                scope,
                reason,
                note,
                time.time(),
                json.dumps(guards),
            ),
        ).lastrowid


def unmute(project, row):
    with store.database() as db:
        if not db.execute(
            "delete from feedback where id=? and (project in (?,'*') or scope='private')",
            (row, project),
        ).rowcount:
            raise ValueError("No such mute")
