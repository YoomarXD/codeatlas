"""Lets an assistant move around the diagram, explain it and add what it knows, through a small MCP server.

The MCP process (python -m codeatlas.adapters.voice) only passes calls on. Names are matched here, and
open windows wait on /api/voice/next for what to do. No model ever sees the screen: it gets the names.
"""

import json
import re
import threading
import time
from collections import Counter

from flask import Blueprint, Response, abort, jsonify, request

from ... import context, findings
from ...layers import OFF, Adapter, active, drawn
from ...store import HOME, configure, load, projects, settings
from . import look, questions, speech

VIEWS = {
    "arrows": "arrows",
    "numbers": "numbers on arrows",
    "colors": "colors",
    "icons": "icons",
    "labels": "names",
    "authors": "who changed it",
    "alerts": "alerts",
    "spots": "hot spots",
    "hours": "changes by hour",
    "minimap": "mini map",
    "stats": "live numbers card",
    "notes": "note markers",
    "captions": "tour captions",
    "speech": "spoken tours",
    "previews": "asset previews",
    "pictures": "pictures for assistants",
    "words": "words on highlighted arrows",
    "allwords": "words on every arrow",
    "dictionary": "visual dictionary",
    "rough": "rough architecture",
    "explainer": "explainer on focus",
    "feedback": "disagree buttons",
    "foldlibs": "fold libraries",
    "newlibs": "new packages",
    "focuslibs": "libraries in focus",
    "mergewords": "group repeated words",
    "quietmodes": "dim other signals",
    "zoomdetail": "detail by zoom",
    "uncalledshade": "shade uncalled share",
}
MOST = 40
STEPS = 60
WAIT = 20
ready = threading.Condition()
commands, windows = [], {}
latest = 0


class Voice(Adapter):
    name = "voice"
    title = "Voice navigation"
    about = "An MCP server that lets a voice assistant or an agent move the diagram, play tours and add notes"
    draws = False
    blueprint = Blueprint("voice", __name__)


ADAPTER = Voice()


@Voice.blueprint.get("/next")
def wait():
    """Held open until there is something to do, so a spoken command reaches the screen at once."""
    after = request.args.get("after", type=int)
    window = request.args["window"][:40]
    with ready:
        windows[window] = (time.time(), request.args["project"])
        if after is None or after > latest:
            return jsonify(after=latest, commands=[])
        # A few windows can wait. More would hold up the server for everyone else.
        waiting = sum(t > time.time() - WAIT for t, _ in windows.values())
        ready.wait_for(lambda: latest > after, timeout=WAIT if waiting <= 5 else 0.5)
        windows[window] = (time.time(), request.args["project"])
        return jsonify(after=latest, commands=[c for c in commands if c["id"] > after])


@Voice.blueprint.post("/seen")
def seen():
    look.receive(request.get_json())
    return "", 204


@Voice.blueprint.get("/voice")
def voice():
    """Who reads tours aloud. An empty name means nobody can, and tours run on a timer."""
    return jsonify(voice=next((name for name, _ in speech.engines(HOME)), ""))


@Voice.blueprint.get("/say")
def say():
    """A text as sound, made on this computer."""
    if request.headers.get("Sec-Fetch-Site") == "cross-site":
        abort(403)
    text = speech.spoken(request.args["text"])
    if not text:
        abort(400)
    try:
        return Response(speech.sound(text, HOME), mimetype="audio/wav")
    except RuntimeError as error:
        return jsonify(error=str(error)), 503


@Voice.blueprint.post("/ask")
def ask():
    """Answer a question about the stop of a tour that is on screen."""
    q = request.get_json()
    project, node = q["project"], str(q["node"])
    root = projects().get(project)
    question = " ".join(str(q["question"]).split())[:400]
    if not root or not question:
        abort(400)
    nodes = (load(project) or {"nodes": []})["nodes"]
    function = next((n for n in nodes if n["id"] == node), None)
    about = {
        "project": project,
        "tour": str(q.get("tour") or "")[:80],
        "node": node,
        "lines": q.get("lines"),
        "caption": str(q.get("caption") or "")[:280],
        "question": question,
    }
    known = {} if function else outline(project, node)
    try:
        return jsonify(questions.answer(project, root, function, known, about))
    except (ValueError, KeyError) as error:
        return jsonify(text=str(error), by=""), 422


def send(**command):
    global latest
    with ready:
        latest += 1
        commands.append({"id": latest, **command})
        del commands[:-20]
        ready.notify_all()


def showing():
    """The project in the window that was active last, or None when no window is open."""
    with ready:
        for key in [k for k, (t, _) in windows.items() if t < time.time() - WAIT - 10]:
            del windows[key]
        return max(windows.values())[1] if windows else None


def catalog(project, asked=()):
    """Everything with a name: functions, the boxes around them, and what adapters added.

    Things that only stand aside, such as other programs on this computer, count when asked for by id.
    """
    snap = load(project) or {"nodes": [], "edges": []}
    found = {}
    for n in snap["nodes"]:
        folders = n["path"].split("/")
        for i in range(1, len(folders)):
            found["/".join(folders[:i])] = (folders[i - 1], "folder")
        found[n["path"]] = (folders[-1], "file")
        scope = n["name"].split(".")
        for i in range(1, len(scope)):
            found.setdefault(
                f"{n['path']}:{'.'.join(scope[:i])}", (scope[i - 1], "class")
            )
        found[n["id"]] = (scope[-1], "function")
    layer = drawn(project)
    for n in layer["nodes"]:
        if not n.get("aside") or n["id"] in asked:
            found[n["id"]] = (n["name"], n["kind"])
    return found, snap["edges"] + [e[:2] for e in layer["edges"]]


def words(text):
    """Words of a name or phrase: "getAuthToken" and "auth_token" both hold "auth"."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def search(found, query):
    """Best matches first. Spoken words rarely match a name exactly, so a shared beginning counts."""
    asked = words(query)
    glued = "".join(asked)
    hits = []
    for key, (name, kind) in found.items():
        own, all_ = words(name), words(key)
        score = 0
        for w in asked:
            if w in own:
                score += 4
            elif any(o.startswith(w) or (len(o) > 3 and w.startswith(o)) for o in own):
                score += 3
            elif w in all_:
                score += 1.5
            elif len(w) > 2 and any(o.startswith(w) for o in all_):
                score += 1
        if glued and glued == "".join(own):
            score += 6
        if score >= 1.5 * max(1, len(asked) / 2):
            hits.append((-score, kind == "function", len(key), key))
    return [h[-1] for h in sorted(hits)]


def resolve(found, name):
    """The id a name means. Raises with the options when it could be several."""
    if name in found:
        return name
    same = [k for k, (n, _) in found.items() if n.lower() == name.lower().strip()]
    if len(same) == 1:
        return same[0]
    options = same or search(found, name)
    if not options:
        raise ValueError(
            f"Nothing on the map matches {name!r}. Try list_nodes with one word"
        )
    if len(same) > 1:
        rows = "\n".join(options[:8])
        raise ValueError(
            f"{name!r} could mean several nodes. Use one of these ids:\n{rows}"
        )
    return options[0]


def pick(arguments):
    project = arguments.get("project")
    names = projects()
    if project and project not in names:
        close = [n for n in names if words(n) == words(project)] or [
            n for n in names if set(words(project)) & set(words(n))
        ]
        if len(close) != 1:
            raise ValueError("Projects: " + ", ".join(sorted(names)))
        project = close[0]
    return project or showing()


def within(end, key):
    """Whether an id is a box or something in it."""
    return end == key or end.startswith((key + "/", key + ":", key + "."))


def list_nodes(arguments):
    project = pick(arguments)
    if not project:
        raise ValueError(
            "No CodeAtlas window is open. Name a project to search it anyway"
        )
    found, edges = catalog(project)
    query = str(arguments.get("query") or "")
    if query:
        ids = search(found, query)
    else:
        # What the diagram shows before anything is opened.
        inner = {
            n["id"] for n in drawn(project)["nodes"] if n.get("path") or n.get("parent")
        }
        ids = [
            k
            for k in found
            if (k not in inner if k.startswith("@") else not re.search("[/:]", k))
        ]
    into, out = Counter(b for _, b in edges), Counter(a for a, _ in edges)
    limit = min(100, int(arguments.get("limit") or 25))

    def links(key):
        if found[key][1] in ("folder", "file", "class"):
            held = sum(
                kind == "function" and within(k, key) for k, (_, kind) in found.items()
            )
            return f"holds {held} functions"
        if key.startswith("@"):
            users = {a for a, b in edges if within(b, key) and not within(a, key)}
            return f"used by {len(users)}"
        return f"called by {into[key]}, calls {out[key]}"

    rows = [f"{found[i][0]} | {found[i][1]} | {i} | {links(i)}" for i in ids[:limit]]
    more = (
        f"\n{len(ids) - limit} more. Add a word to narrow it"
        if len(ids) > limit
        else ""
    )
    return (
        f"{project}: name | kind | id | links\n"
        + "\n".join(rows or ["No match"])
        + more
    )


def outline(project, node):
    """What the names alone say about a part without code of its own, such as a folder or a service."""
    found, edges = catalog(project, [node])
    name, kind = found.get(node, (node, "part"))

    def names(ids):
        return list(dict.fromkeys(found[i][0] if i in found else i for i in ids))[:25]

    return {
        "name": name,
        "kind": kind,
        "holds": names(k for k in found if k != node and within(k, node)),
        "used by": names(
            a for a, b in edges if within(b, node) and not within(a, node)
        ),
        "uses": names(b for a, b in edges if within(a, node) and not within(b, node)),
    }


def window_for(arguments):
    project = pick(arguments)
    if not showing():
        raise ValueError("No CodeAtlas window is open")
    return project


def focus_node(arguments):
    project = window_for(arguments)
    if not arguments.get("node"):
        send(action="project", project=project)
        return f"Showing {project}"
    found, _ = catalog(project, [arguments["node"]])
    key = resolve(found, str(arguments["node"]))
    send(action="focus", project=project, ids=[key])
    return f"Moved to {found[key][0]} ({key})"


def highlight_nodes(arguments):
    project = window_for(arguments)
    asked = arguments.get("nodes") or []
    found, edges = catalog(project, asked)
    keys = [
        resolve(found, str(n)) for n in ([asked] if isinstance(asked, str) else asked)
    ]
    if not keys:
        send(action="highlight", project=project, ids=[])
        return "Highlight cleared"
    also, chosen = arguments.get("also") or "nothing", dict.fromkeys(keys)

    if also != "nothing":
        for key in keys:
            for a, b in edges:
                if (
                    also in ("callers", "both")
                    and within(b, key)
                    and not within(a, key)
                ):
                    chosen[a] = None
                if also in ("calls", "both") and within(a, key) and not within(b, key):
                    chosen[b] = None
    ids = list(chosen)[:MOST]
    send(action="highlight", project=project, ids=ids)
    rest = f" The first {MOST} of {len(chosen)}." if len(chosen) > MOST else ""
    names = ", ".join(found.get(i, (i.split(":")[-1],))[0] for i in ids[:12])
    return (
        f"Highlighted {len(ids)}: {names}{' and more' if len(ids) > 12 else ''}.{rest}"
    )


def layers_known():
    return VIEWS | {a.name: a.title.lower() for a in active() if a.draws}


def toggle_layer(arguments):
    known, asked = layers_known(), str(arguments["layer"]).lower().strip()
    key = next((k for k, title in known.items() if asked in (k, title)), None)
    if not key:
        close = [
            k for k, title in known.items() if set(words(asked)) & {*words(title), k}
        ]
        if len(close) != 1:
            raise ValueError(
                "Layers: " + ", ".join(f"{k} ({t})" for k, t in known.items())
            )
        key = close[0]
    on = arguments.get("on")

    def change(data):
        nonlocal on
        if not isinstance(on, bool):
            on = not data["layers"].get(key, key not in OFF)
        data["layers"][key] = on

    configure(change)
    send(action="layer", layer=key, on=on)
    return f"{known[key].capitalize()} {'on' if on else 'off'}"


def see_screen(arguments):
    """The answer comes from the window, so it also shows whether an earlier command moved it."""
    if not settings()["layers"].get("pictures", True):
        raise ValueError("Pictures for assistants are switched off in What to show")
    window_for({})
    return look.ask(send, arguments.get("picture") is not False)


def project_for(arguments):
    """The project to work on. Notes need no open window, so a name is enough."""
    project = pick(arguments)
    if not project:
        raise ValueError("No CodeAtlas window is open, so name the project")
    return project


def list_unknown(arguments):
    project = project_for(arguments)
    rows = context.unknown(project)
    kind = str(arguments.get("kind") or "")
    if kind:
        kinds = {"function": ("function",), "symbol": ("symbol",)}.get(kind)
        rows = [
            r
            for r in rows
            if (
                r["kind"] in kinds if kinds else r["kind"] not in ("function", "symbol")
            )
        ]
    asked = words(str(arguments.get("query") or ""))
    if asked:
        rows = [
            r for r in rows if all(w in words(r["id"] + " " + r["name"]) for w in asked)
        ]
    limit = min(100, int(arguments.get("limit") or 25))
    shown = [
        " | ".join(
            (
                r["name"],
                r["kind"],
                r["id"],
                r["why"],
                r["hint"],
                f"{r['notes']} notes"
                + (", waiting for the worker" if r["waiting"] else ""),
            )
        )
        for r in rows[:limit]
    ]
    more = f"\n{len(rows) - limit} more" if len(rows) > limit else ""
    return (
        f"{project}: name | kind | id | why | hint | notes\n"
        + "\n".join(shown or ["Nothing is unknown"])
        + more
    )


def targets(project, names):
    """Ids of nodes, which can also be a function or part inside an adapter's box."""
    found, _ = catalog(project)
    names = [names] if isinstance(names, str) else names
    return [
        str(n) if context.exists(project, str(n)) else resolve(found, str(n))
        for n in names
    ]


def add_note(arguments):
    project, agent = project_for(arguments), str(arguments.get("agent") or "").strip()
    if not agent:
        raise ValueError("Say who you are in agent, so the note can be traced")
    if not str(arguments.get("text") or "").strip():
        raise ValueError("The note is empty")
    (node,) = targets(project, str(arguments["node"]))
    row = context.send_back(project, node, str(arguments["text"]), agent)
    return f"Note {row} is on {node}, and the worker will look at it again"


def requeue(arguments):
    project, agent = project_for(arguments), str(arguments.get("agent") or "").strip()
    if not agent:
        raise ValueError("Say who you are in agent, so this can be traced")
    nodes = targets(project, arguments.get("nodes") or [])[:20]
    if not nodes:
        raise ValueError("Name at least one node")
    for node in nodes:
        context.send_back(project, node, "", agent)
    return "The worker will look again at " + ", ".join(nodes)


def lines_of(step, node, functions, at):
    """The lines a step points at, as [first, last], checked against the function they are in."""
    asked = step.get("lines")
    if asked in (None, "", []):
        return node, None
    numbers = [int(n) for n in re.findall(r"\d+", str(asked))]
    if not numbers:
        raise ValueError(f"Step {at}: write lines as 12-18")
    first, last = min(numbers), max(numbers)
    if node not in functions:
        # A file with lines means the function around them.
        inside = [
            n
            for n in functions.values()
            if n["path"] == node and n["line"] <= first and last <= n["end"]
        ]
        if not inside:
            raise ValueError(
                f"Step {at}: no single function in {node} holds lines {first}-{last}"
            )
        node = max(inside, key=lambda n: n["line"])["id"]
    n = functions[node]
    if first < n["line"] or last > n["end"]:
        raise ValueError(
            f"Step {at}: {node} covers lines {n['line']}-{n['end']} of its file, not {first}-{last}"
        )
    return node, [first, last]


def play_tour(arguments):
    """Check the whole sequence first, so a tour never stops halfway because of a wrong name."""
    project = window_for(arguments)
    asked = arguments.get("steps") or []
    named = [n for s in asked for n in (s.get("node"), *(s.get("highlight") or ()))]
    found, _ = catalog(project, named)
    functions = {n["id"]: n for n in (load(project) or {"nodes": []})["nodes"]}
    if not asked or len(asked) > STEPS:
        raise ValueError(f"A tour has 1 to {STEPS} steps")
    steps = []
    for at, step in enumerate(asked, 1):
        try:
            node = resolve(found, str(step["node"]))
            also = step.get("highlight") or []
            also = [
                resolve(found, str(n))
                for n in ([also] if isinstance(also, str) else also)
            ]
        except KeyError:
            raise ValueError(f"Step {at} needs a node") from None
        except ValueError as error:
            raise ValueError(f"Step {at}: {error}") from None
        node, lines = lines_of(step, node, functions, at)
        steps.append(
            {
                "node": node,
                "highlight": [n for n in dict.fromkeys(also) if n != node][:MOST],
                "lines": lines,
                "caption": str(step.get("caption") or "")[:280],
            }
        )
    title = str(arguments.get("title") or "Tour")[:80]
    send(action="tour", project=project, title=title, steps=steps)
    return f"Playing {title!r} with {len(steps)} steps"


def list_findings(arguments):
    active, muted, rules = findings.catalog(project_for(arguments), full=True)
    rows = muted if arguments.get("muted") else active
    start = max(0, int(arguments.get("offset", 0)))
    return json.dumps(
        {"total": len(rows), "findings": rows[start : start + 100], "rules": rules}
    )


def mute_finding(arguments):
    row = findings.mute(project_for(arguments), arguments)
    return f"Muted. Feedback ID {row}"


def unmute_finding(arguments):
    findings.unmute(project_for(arguments), arguments["feedback"])
    return "Unmuted"


TOOLS = {
    t.__name__: t
    for t in (
        list_nodes,
        focus_node,
        highlight_nodes,
        toggle_layer,
        see_screen,
        play_tour,
        list_unknown,
        add_note,
        requeue,
        list_findings,
        mute_finding,
        unmute_finding,
        questions.next_question,
        questions.answer_question,
    )
}


@Voice.blueprint.post("/call")
def call():
    q = request.get_json()
    tool = TOOLS.get(q.get("tool"))
    if not tool:
        return jsonify(ok=False, text="Unknown tool")
    try:
        return jsonify(ok=True, text=tool(q.get("arguments") or {}))
    except (ValueError, KeyError, TypeError) as error:
        return jsonify(ok=False, text=str(error))
