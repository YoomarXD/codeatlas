"""Notes that send something unknown back to the scanning worker, who wrote them, and how to undo them."""

import json
import time

from . import layers
from .store import database, load
from .structure import SECRET

LONGEST = 500
# Names a disassembler makes up when it knows nothing.
MADE_UP = ("FUN_", "sub_", "thunk_FUN_", "LAB_")


def own_key(node):
    """Notes are shared by functions with the same structure. One with context belongs to one node."""
    return "node:" + node


def current(db, project, node):
    """The explanation that was written for this node alone."""
    return db.execute(
        "select version,model,body from notes where project=? and signature=?",
        (project, own_key(node)),
    ).fetchone()


def put_back(db, project, node, kept):
    db.execute(
        "delete from notes where project=? and signature=?", (project, own_key(node))
    )
    if kept:
        db.execute(
            "insert into notes values(?,?,?,?,?)", (project, own_key(node), *kept)
        )


def written(project, node):
    """The notes that still count for a node, oldest first."""
    with database() as db:
        return [
            {"from": author or "the owner of the project", "note": body}
            for author, body in db.execute(
                "select author,body from context where project=? and node=? and undone is null and body!='' order by id",
                (project, node),
            )
        ]


def history(project, node):
    """Everything that was sent back for a node, newest first."""
    with database() as db:
        return [
            dict(
                zip(("id", "author", "ts", "body", "state", "undone"), row, strict=True)
            )
            for row in db.execute(
                "select id,author,ts,body,state,undone from context where project=? and node=? order by id desc",
                (project, node),
            )
        ]


def marks(db, project):
    """Per node: how many notes count, and whether the worker still has to look."""
    return {
        node: [count, bool(waiting)]
        for node, count, waiting in db.execute(
            "select node,sum(body!=''),sum(state='waiting') from context where project=? and undone is null group by node",
            (project,),
        )
    }


def stamp(db, project):
    """Changes whenever an explanation is written, replaced or taken back."""
    notes = db.execute(
        "select count(*) from notes where project=?", (project,)
    ).fetchone()[0]
    done = db.execute(
        "select count(*) from context where project=? and (state!='waiting' or undone is not null)",
        (project,),
    ).fetchone()[0]
    updated = db.execute(
        "select max(rowid) from notes where project=?", (project,)
    ).fetchone()[0]
    return notes + done * 100000 + (updated or 0)


def exists(project, node):
    """Whether this is a function or something an adapter drew. A box can hold thousands, so it is not listed."""
    if node.startswith("@"):
        return layers.owner_of(project, node)[0] is not None
    snap = load(project) or {"nodes": []}
    return any(n["id"] == node for n in snap["nodes"])


def send_back(project, node, body="", author=""):
    """Queue a node for another look, with a note of context when there is one."""
    body, author = body.strip(), author.strip()
    if len(body) > LONGEST or len(author) > 40:
        raise ValueError(f"A note can have up to {LONGEST} characters")
    if SECRET.search(body):
        raise ValueError("The note looks like it contains a secret")
    if not exists(project, node):
        raise ValueError("That is not on the map")
    now = time.time()
    with database() as db:
        kept = current(db, project, node)
        # Only the newest request waits. The worker reads every note that counts anyway.
        db.execute(
            "update context set state='merged' where project=? and node=? and state='waiting'",
            (project, node),
        )
        row = db.execute(
            "insert into context(project,node,author,ts,body,before,state) values(?,?,?,?,?,?,'waiting')",
            (project, node, author, now, body, json.dumps(kept)),
        ).lastrowid
        db.execute(
            "insert or replace into queue(project,node,signature,ts,asked) values(?,?,'',?,?)",
            (project, node, now, row),
        )
    return row


def finish(db, row, state):
    """Say how the worker's look ended. If the note was taken back meanwhile, so is its answer."""
    db.execute("update context set state=? where id=?", (state[:200], row))
    gone = db.execute(
        "select project,node,before from context where id=? and undone is not null",
        (row,),
    ).fetchone()
    if gone:
        put_back(db, gone[0], gone[1], json.loads(gone[2]))


def undo(row):
    """Take a note back. The explanation from before returns, unless later notes still count."""
    with database() as db:
        found = db.execute(
            "select project,node,before from context where id=? and undone is null",
            (row,),
        ).fetchone()
        if not found:
            return False
        project, node, before = found
        db.execute("update context set undone=? where id=?", (time.time(), row))
        db.execute(
            "delete from queue where project=? and node=? and asked=?",
            (project, node, row),
        )
        later = db.execute(
            "select 1 from context where project=? and node=? and undone is null and id>?",
            (project, node, row),
        ).fetchone()
        if not later:
            put_back(db, project, node, json.loads(before))
    if later:
        send_back(project, node)
    return True


def why_unknown(n, note):
    """Why nobody can say yet what a function does, or an empty string."""
    if n["secret"]:
        return ""
    if not note:
        return "never explained"
    return "the explanation is unsure" if note.get("confidence") == "low" else ""


def unknown(project):
    """Everything on the map that nobody has explained, services first and then the most used code."""
    snap = load(project) or {"nodes": [], "edges": []}
    with database() as db:
        notes = {
            key: json.loads(body)
            for key, body in db.execute(
                "select signature,body from notes where project=?", (project,)
            )
        }
        state = marks(db, project)
    found = []

    def add(node, name, kind, why, hint=""):
        count, waiting = state.get(node, (0, False))
        found.append(
            {
                "id": node,
                "name": name,
                "kind": kind,
                "why": why,
                "hint": hint,
                "notes": count,
                "waiting": waiting,
            }
        )

    layer = layers.drawn(project)
    for n in layer["nodes"]:
        if n.get("unknown") and own_key(n["id"]) not in notes:
            facts = "; ".join(f"{k}: {v}" for k, v in n.get("facts", ()))
            add(n["id"], n["name"], n["kind"], "not recognized", facts[:200])
    sources = {n["id"]: n.get("source") for n in layer["nodes"] if "parts" in n}
    for n in layer["nodes"]:
        for part in n.get("parts") or () if not sources.get(n["id"]) else ():
            node = f"{n['id']}:{part}"
            if own_key(node) not in notes:
                add(node, part, "symbol", f"the source of {n['name']} is not here")
    calls = {}
    for _, b in snap["edges"]:
        calls[b] = calls.get(b, 0) + 1
    for n in sorted(snap["nodes"], key=lambda n: -calls.get(n["id"], 0)):
        note = notes.get(own_key(n["id"])) or notes.get(n["signature"])
        why = "" if n["test"] else why_unknown(n, note)
        if why:
            add(
                n["id"],
                n["name"],
                "function",
                why,
                f"called by {calls.get(n['id'], 0)}",
            )
    return found
