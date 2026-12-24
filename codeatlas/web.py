import json
import secrets
import subprocess
import threading
import time
from collections import Counter
from functools import wraps

from flask import Flask, abort, g, has_request_context, jsonify, request
from google.protobuf.json_format import MessageToDict
from google.protobuf.message import DecodeError
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
    ExportTraceServiceResponse,
)
from waitress import serve

from . import agents, analyze, context, findings, insight, layers
from .changes import body as source_body
from .changes import steps
from .monitor import limits, watch
from .roles import action, classify, split
from .store import (
    HOME,
    configure,
    database,
    history,
    init,
    load,
    newly_read,
    projects,
    settings,
    suffix,
)
from .structure import SECRET
from .telemetry import ingest, metrics, weekly

OPEN = "resolved is null and dismissed is null"
# What the toggle panel can switch, besides the layer of each adapter.
VIEWS = (
    "arrows",
    "numbers",
    "colors",
    "icons",
    "labels",
    "authors",
    "alerts",
    "spots",
    "hours",
    "minimap",
    "stats",
    "notes",
    "captions",
    "previews",
    "words",
    "allwords",
    "dictionary",
    "rough",
    "explainer",
    "feedback",
    "foldlibs",
    "newlibs",
    "focuslibs",
    "mergewords",
    "quietmodes",
    "zoomdetail",
    "uncalledshade",
)
LAYOUTS = ("", "TB", "LR", "condensed", "grouped")

app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=8 * 1024 * 1024, TRUSTED_HOSTS=["localhost", "127.0.0.1"]
)
for _adapter in layers.installed().values():
    if _adapter.blueprint:
        app.register_blueprint(_adapter.blueprint, url_prefix="/api/" + _adapter.name)


def measured(function):
    """Trace CodeAtlas's own HTTP work, including nested reads, without profiling other apps."""

    @wraps(function)
    def wrapped(*args, **kwargs):
        if not has_request_context() or not hasattr(g, "observed"):
            return function(*args, **kwargs)
        span = secrets.token_hex(8)
        parent = g.parent
        g.parent = span
        start = time.perf_counter_ns()
        failed = False
        try:
            return function(*args, **kwargs)
        except Exception:
            failed = True
            raise
        finally:
            g.parent = parent
            elapsed = (time.perf_counter_ns() - start) / 1e6
            name = (
                (
                    "codeatlas.web"
                    if function.__module__ == "__main__"
                    else function.__module__
                ).replace(".", "/")
                + ".py:"
                + function.__name__
            )
            g.observed.append(
                (time.time(), g.trace, span, parent, name, elapsed, int(failed))
            )

    return wrapped


load = measured(load)
metrics = measured(metrics)
weekly = measured(weekly)
steps = measured(steps)


@app.before_request
def local():
    if request.blueprint and request.blueprint not in {a.name for a in layers.active()}:
        abort(404)
    if request.path.startswith("/api/"):
        g.parent = ""
        g.trace = secrets.token_hex(16)
        g.observed = []
    if request.method == "POST" and request.headers.get("Origin") not in (
        None,
        request.host_url.rstrip("/"),
    ):
        abort(403)


@app.after_request
def protect(response):
    if getattr(g, "observed", None):
        with database() as db:
            sid = db.execute(
                "select max(id) from snapshots where project='CodeAtlas'"
            ).fetchone()[0]
            if sid:
                db.executemany(
                    "insert into spans values('CodeAtlas',?,?,?,?,?,?,?,null,?,null)",
                    [
                        (ts, sid, trace, span, parent, name, ms, err)
                        for ts, trace, span, parent, name, ms, err in g.observed
                    ],
                )
    response.headers.setdefault(
        "Content-Security-Policy",
        "frame-ancestors 'self' http://localhost:3000 http://127.0.0.1:3000",
    )
    response.headers["Cache-Control"] = (
        "no-store" if request.path.startswith("/api") else "private,max-age=60"
    )
    return response


@app.get("/")
def dashboard():
    return app.send_static_file("index.html")


@app.get("/api/projects")
@measured
def listing():
    with database() as db:
        health = {k: [ts, e] for k, ts, e in db.execute("select * from health")}
        count = db.execute(
            "select count(*) from budget where ts>?", (time.time() - 86400,)
        ).fetchone()[0]
        attention = Counter(f["project"] for f in findings.visible(db))
    return jsonify(
        projects=sorted(projects(), key=str.lower),
        attention=attention,
        settings=settings(),
        adapters=layers.describe(),
        health=health,
        weekly=weekly(),
        calls=count,
        cap=analyze.CAP,
    )


@measured
def selected():
    project = request.args["project"]
    if project not in projects():
        abort(404)
    hist = history(project)
    if not hist:
        abort(404, "Waiting for first scan")
    sid = request.args.get("id", type=int) or hist[0][0]
    index = next((i for i, r in enumerate(hist) if r[0] == sid), None)
    if index is None:
        abort(404)
    return project, hist, index


@app.get("/api/graph")
@measured
def graph():
    project, hist, index = selected()
    snap = load(project, hist[index][0])
    before = load(project, hist[index + 1][0]) if index + 1 < len(hist) else None
    previous = {n["id"]: n["version"] for n in before["nodes"]} if before else {}
    unread = newly_read(before, snap.pop("languages", []))
    with database() as db:
        notes = {
            k: (v, model, json.loads(body))
            for k, v, model, body in db.execute(
                "select signature,version,model,body from notes where project=?",
                (project,),
            )
        }
        touched = agents.last_touch(db, project, snap["ts"] if index else None)
        written = context.stamp(db, project)
    # Uncommitted code found by the very first scan was written at some unknown earlier time.
    began = hist[-1][1] + 1
    called = {b for _, b in snap["edges"]}
    calling = {a for a, _ in snap["edges"]}
    suggestions = split(project, snap)
    stamps = insight.note_versions(project, snap) if notes else {}
    for n in snap["nodes"]:
        note = notes.get(context.own_key(n["id"])) or notes.get(n["signature"])
        if note:
            n.update(
                note=note[2],
                model=note[1],
                stale=note[0] != stamps[n["id"]],
            )
        n["status"] = (
            (
                "added"
                if n["id"] not in previous
                else "changed"
                if previous[n["id"]] != n["version"]
                else ""
            )
            if before and suffix(n) not in unread
            else ""
        )
        changes = n.pop("changes", [])
        n["churn"] = len(changes)
        n["shape"], n["icon"] = classify(n, n["id"] in called, n["id"] in calling)
        n["word"] = action(n)
        if not n.get("by"):
            n["by"] = touched.get(n["path"])
            # A later change that no agent accounts for makes the older edit the wrong answer.
            latest = changes[-1] if changes and changes[-1] > began else 0
            if latest > (n["by"] or {"ts": 0})["ts"]:
                n["by"] = {"agent": "", "ts": latest, "sure": False}
        # These only matter to the scanner, and make up half of a large response.
        for key in ("calls", "signature", "version"):
            del n[key]
    snap["removed"] = sorted(previous.keys() - {n["id"] for n in snap["nodes"]})
    coverage = HOME / ("coverage-" + str(snap["id"]) + ".json")
    if coverage.exists():
        files = json.loads(coverage.read_text())["files"]
        for n in snap["nodes"]:
            if n["path"] in files:
                lines = files[n["path"]]["executed_lines"]
                n["covered"] = any(n["line"] < i <= n["end"] for i in lines)
    around = layers.drawn(project)
    for n in around["nodes"]:
        explain(n, notes)
    return jsonify(
        **snap,
        first=before is None,
        noteCount=written,
        priorEdges=before["edges"] if before else [],
        slow=limits()["slow_ms"],
        suggestions=suggestions,
        layers=around,
    )


def explain(n, notes):
    """Add what the worker wrote about something without code of its own."""
    note = notes.get(context.own_key(n["id"]))
    if note:
        n.update(note=note[2], model=note[1])


@app.get("/api/box")
@measured
def box():
    """What an adapter's box opens to."""
    project = request.args["project"]
    if project not in projects():
        abort(404)
    found = layers.opened(project, request.args["id"], "whole" in request.args)
    if not found:
        abort(404)
    with database() as db:
        notes = {
            k: ("", model, json.loads(body))
            for k, model, body in db.execute(
                "select signature,model,body from notes where project=? and signature like 'node:@%'",
                (project,),
            )
        }
    for n in found["nodes"] if notes else ():
        explain(n, notes)
    return jsonify(found)


@app.get("/api/box/source")
@measured
def box_source():
    project = request.args["project"]
    if project not in projects():
        abort(404)
    node, adapter = layers.owner_of(project, request.args["node"])
    if not node:
        abort(404)
    code, reason, language = adapter.source(project, node, request.args["node"])
    if code and SECRET.search(code):
        code, reason = None, "Hidden, because it may contain a secret"
    return jsonify(code=code, reason=reason, language=language)


@app.get("/api/timeline")
@measured
def timeline():
    """What changed in each snapshot, for scrubbing back through the hours."""
    project, _, _ = selected()
    return jsonify(steps(project))


@app.get("/api/source")
@measured
def source():
    """The body of one function, exactly as it was in the selected snapshot."""
    project, hist, index = selected()
    snap = load(project, hist[index][0])
    node = next((n for n in snap["nodes"] if n["id"] == request.args["node"]), None)
    if not node:
        abort(404)
    code, reason = source_body(projects()[project], snap["rev"], node)
    return jsonify(code=code, reason=reason)


@app.get("/api/live")
@measured
def live():
    project, hist, index = selected()
    result = metrics(project, hist[index][0], hist[index - 1][1] if index else None)
    with database() as db:
        result["notes"] = context.stamp(db, project)
        result["context"] = context.marks(db, project)
        result["alerts"], result["muted"], result["rules"] = findings.catalog(
            project, result
        )
        result["remarks"] = [
            dict(zip(("id", "node", "agent", "ts", "body"), r, strict=True))
            for r in db.execute(
                "select id,node,agent,ts,body from remarks where project=? order by ts desc",
                (project,),
            )
        ]
        result["footprint"] = agents.footprint(db, project)
    result["layers"], result["parts"] = layers.status(project)
    return jsonify(**result, latest=hist[0][0])


@app.post("/api/findings")
def feedback():
    project, _, _ = selected()
    q = request.get_json()
    try:
        if "undo" in q:
            findings.unmute(project, q["undo"])
        else:
            findings.mute(project, q)
        return "", 204
    except (ValueError, KeyError) as error:
        return jsonify(error=str(error)), 400


@app.post("/api/alerts/<int:row>/dismiss")
def dismiss(row):
    with database() as db:
        db.execute("update alerts set dismissed=? where rowid=?", (time.time(), row))
    return "", 204


@app.post("/api/remarks")
def remark():
    """Sticky notes from agents. Nothing tells an agent to call this unless the user does."""
    q = request.get_json()
    project = q["project"]
    snap = load(project) if project in projects() else None
    if not snap:
        abort(404, "Unknown project")
    body, agent = str(q["text"]).strip(), str(q["agent"]).strip()
    if not body or len(body) > 500 or not agent or len(agent) > 40:
        abort(400, "Notes need an agent name and up to 500 characters of text")
    if SECRET.search(body):
        abort(400, "The note looks like it contains a secret")
    target = str(q["node"]).strip("/")
    ids = {n["id"] for n in snap["nodes"]}
    boxes = {n["path"] for n in snap["nodes"]}
    boxes |= {p.rsplit("/", i)[0] for p in boxes for i in range(1, p.count("/") + 1)}
    boxes |= {i.rsplit(".", 1)[0] for i in ids if "." in i.split(":", 1)[1]}
    if target not in ids | boxes:
        named = [n["id"] for n in snap["nodes"] if n["name"] == target]
        if len(named) != 1:
            abort(404, "No single function, file or folder matches that name")
        target = named[0]
    with database() as db:
        row = db.execute(
            "insert into remarks(project,node,agent,ts,body) values(?,?,?,?,?)",
            (project, target, agents.label(agent), time.time(), body),
        ).lastrowid
    return jsonify(id=row, node=target), 201


@app.post("/api/remarks/<int:row>/delete")
def unremark(row):
    with database() as db:
        db.execute("delete from remarks where id=?", (row,))
    return "", 204


def known_project(name):
    return name if name in projects() else abort(404, "Unknown project")


@app.get("/api/context")
@measured
def sent():
    """The notes on one node, who wrote them, and what the worker made of them."""
    project = known_project(request.args["project"])
    return jsonify(context.history(project, request.args["node"]))


@app.post("/api/context")
def send_back():
    """Send an unknown node back to the worker, with or without a note. From the dashboard, you wrote it."""
    q = request.get_json()
    try:
        row = context.send_back(
            known_project(q["project"]), str(q["node"]), str(q.get("note") or "")
        )
    except ValueError as error:
        return jsonify(error=str(error)), 400
    return jsonify(id=row), 201


@app.post("/api/context/<int:row>/undo")
def take_back(row):
    return ("", 204) if context.undo(row) else abort(404)


@app.get("/api/unknown")
@measured
def unknown():
    return jsonify(context.unknown(known_project(request.args["project"])))


@app.post("/api/sketch")
@app.post("/api/explain")
def model_view():
    project, hist, index = selected()
    snap = load(project, hist[index][0])
    q = request.get_json()
    try:
        if request.path == "/api/sketch":
            return jsonify(insight.sketch(project, snap, q.get("path", [])))
        if index:
            raise ValueError("Open the latest snapshot to explain this code")
        return jsonify(
            insight.explain(
                project, snap, q["node"], q.get("force") is True, q.get("members")
            )
        )
    except (ValueError, OSError, KeyError) as exc:
        return jsonify(error=str(exc)), 422


@app.post("/api/settings")
def preferences():
    q = request.get_json()

    def change(data):
        if "sketchDepth" in q:
            if q["sketchDepth"] not in ("expand", "next", "all"):
                abort(400)
            data["sketchDepth"] = q["sketchDepth"]
        elif "spotCount" in q:
            if type(q["spotCount"]) is not int or not 1 <= q["spotCount"] <= 25:
                abort(400)
            data["spotCount"] = q["spotCount"]
        elif "notify" in q:
            data["notify"] = [str(k)[:60] for k in q["notify"]][:50]
        elif "layer" in q:
            known = {a["name"] for a in layers.describe() if a["draws"]}
            if q["layer"] not in {*VIEWS, *known} or not isinstance(q["on"], bool):
                abort(400)
            data["layers"][q["layer"]] = q["on"]
        elif "adapter" in q:
            if q["adapter"] not in layers.installed() or not isinstance(q["on"], bool):
                abort(400)
            data["adapters"][q["adapter"]] = q["on"]
        elif "split" in q:
            data["splits"].setdefault(q["project"], {})[q["box"]] = q["split"]
        elif q["layout"] not in LAYOUTS:
            abort(400)
        elif "box" in q:
            data["layouts"].setdefault(q["project"], {})[q["box"]] = q["layout"]
        else:
            data["layout"] = q["layout"]

    saved = configure(change)
    if "adapter" in q:
        layers.refresh()
    return jsonify(saved)


@app.post("/api/refresh")
def look_again():
    names = request.get_json().get("projects")
    layers.refresh([n for n in names if n in projects()] if names else None)
    return "", 204


@app.post("/api/notify")
def notify():
    """Grafana sends every firing alert here. Only the kinds chosen in settings interrupt."""
    allowed = settings()["notify"]
    places = []
    with database() as db:
        allowed_nodes = {
            (f["project"], f["kind"], f["node"] or "") for f in findings.visible(db)
        }
        for item in request.get_json().get("alerts", []):
            tag = item.get("labels", {})
            if item.get("status") != "firing" or tag.get("kind") not in allowed:
                continue
            if (
                tag.get("project"),
                tag["kind"],
                tag.get("node", ""),
            ) not in allowed_nodes:
                continue
            fresh = db.execute(
                f"update alerts set notified=? where project=? and kind=? and coalesce(node,'')=? and notified is null and {OPEN}",
                (time.time(), tag.get("project"), tag["kind"], tag.get("node", "")),
            ).rowcount
            if fresh:
                places.append((tag["kind"], tag["project"], tag.get("node", "")))
    if places:
        kinds = sorted({k for k, _, _ in places})
        lines = [f"{project}  {node}" for _, project, node in places[:4]]
        if len(places) > 4:
            lines.append(f"and {len(places) - 4} more")
        subprocess.run(
            [
                "notify-send",
                "--app-name=CodeAtlas",
                "--",
                ", ".join(kinds),
                "\n".join(lines),
            ],
            check=False,
            timeout=10,
        )
    return jsonify(sent=len(places))


@app.post("/api/ask")
@measured
def question():
    project, hist, index = selected()
    if index:
        abort(409)
    q = request.get_json()
    node = next((n for n in load(project)["nodes"] if n["id"] == q["node"]), None)
    if not node:
        abort(404)
    try:
        note = analyze.ask(
            project,
            projects()[project],
            node,
            q["question"][:400],
            {
                "timing": metrics(project, hist[0][0])["nodes"].get(node["id"]),
                "note": q.get("note"),
            },
        )
        if note is None:
            raise insight.limit_error()
        return jsonify(note)
    except (ValueError, OSError, KeyError) as exc:
        return jsonify(explanation=str(exc)), 422


@app.post("/v1/traces")
def otlp():
    binary = request.mimetype == "application/x-protobuf"
    try:
        if binary:
            payload = MessageToDict(ExportTraceServiceRequest.FromString(request.data))
        else:
            payload = request.get_json()
        missed = ingest(payload)
    except (ValueError, KeyError, TypeError, DecodeError) as exc:
        return str(exc), 400
    result = ExportTraceServiceResponse()
    if missed:
        result.partial_success.rejected_spans = missed
        result.partial_success.error_message = (
            "Unmatched, ambiguous or outside current revision"
        )
    if binary:
        return (
            result.SerializeToString(),
            200,
            {"Content-Type": "application/x-protobuf"},
        )
    return jsonify(MessageToDict(result))


@app.get("/metrics")
def prometheus():
    with database() as db:
        alerts = {
            (f["project"], f["kind"], f["node"] or "", f["agent"] or "")
            for f in findings.visible(db)
        }
        age = db.execute("select min(ts) from health").fetchone()[0] or 0
        numbers = db.execute(
            "select project,name,value from numbers where name!='snapshot'"
        ).fetchall()
        busy = db.execute(
            "select project,max(snapshot) from spans where ts>? group by project",
            (time.time() - 300,),
        ).fetchall()
        tokens = db.execute(
            "select project,agent,sum(tokens) from usage where ts>? group by project,agent",
            (time.time() - 604800,),
        ).fetchall()
        edits = db.execute(
            "select project,agent,count(*) from edits where ts>? and agent!='' group by project,agent",
            (time.time() - 604800,),
        ).fetchall()
        calls = db.execute(
            "select count(*) from budget where ts>?", (time.time() - 86400,)
        ).fetchone()[0]
    lines = []

    def emit(name, value, **tags):
        text = ",".join(
            f"{k}={json.dumps(str(v), ensure_ascii=False)}" for k, v in tags.items()
        )
        lines.append(f"codeatlas_{name}{{{text}}} {value}")

    emit("watch_age_seconds", round(time.time() - age, 2))
    emit("analyzer_calls", calls)
    emit("analyzer_cap", analyze.CAP)
    emit("alert", 0, project="all", kind="baseline", node="", agent="")
    for project, kind, node, agent in alerts:
        emit("alert", 1, project=project, kind=kind, node=node, agent=agent)
        name = (
            node.split(":", 1)[-1] + "()"
            if ":" in node and not node.startswith("@")
            else node
        )
        summary = "slower" if kind == "Latency regression" else kind
        title = f"{name} in {project}: {summary}" if name else f"{project}: {summary}"
        emit("finding", 1, project=project, node=node, title=title, kind=kind)
    for project, name, value in numbers:
        emit(name, value, project=project)
    for project, sid in busy:
        total = metrics(project, sid)["summary"]
        if total["count"]:
            emit("calls_per_second", total["count"] / 300, project=project)
            emit("latency_p95_ms", total["p95"], project=project)
            emit("error_ratio", total["errors"] / total["count"], project=project)
    for project, agent, value in tokens:
        emit("agent_tokens", value, project=project, agent=agent)
    for project, agent, value in edits:
        emit("agent_edits", value, project=project, agent=agent)
    for vendor, rate in weekly().items():
        if rate:
            emit("weekly_percent", rate["percent"], vendor=vendor)
    return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain; version=0.0.4"}


if __name__ == "__main__":
    init()
    threading.Thread(target=watch, daemon=True).start()
    # Adapters can hold a request open while they wait for something to happen.
    serve(app, host="127.0.0.1", port=8741, threads=12)
