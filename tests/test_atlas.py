import json
import sqlite3
import subprocess
import time

import pytest

from codeatlas import agents, analyze, roles, store, telemetry, web
from codeatlas.structure import connect, parse
from codeatlas.web import app


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "src"
    root.mkdir()
    monkeypatch.setattr(store, "HOME", tmp_path / "data")
    store.init()
    (store.HOME / "projects.json").write_text(json.dumps({"demo": str(root)}))

    def git(*args):
        subprocess.run(
            [
                "git",
                "-C",
                root,
                "-c",
                "user.name=Atlas",
                "-c",
                "user.email=atlas@example.invalid",
                *args,
            ],
            check=True,
            capture_output=True,
        )

    git("init")
    (root / "app.py").write_text(
        "def run():\n    return helper()\n\ndef helper():\n    return 1\n"
    )
    git("add", "app.py")
    git("commit", "-m", "baseline")
    return root, git


def test_git_history_and_no_cost(repo):
    root, git = repo
    assert store.scan("demo", root) == []
    initial = store.load("demo")
    assert not initial["draft"] and initial["edges"] == [
        ["app.py:run", "app.py:helper"]
    ]
    assert not store.scan("demo", root)
    assert len(store.history("demo")) == 1
    path = root / "app.py"
    path.write_text(path.read_text().replace("helper", "compute"))
    assert store.scan("demo", root) == []
    assert store.load("demo")["draft"]
    path.rename(root / "new.py")
    assert store.scan("demo", root) == []
    (root / "new.py").write_text(
        "def run():\n    for i in range(5):\n        compute()\n\ndef compute():\n    return 1\n"
    )
    assert [n["name"] for n in store.scan("demo", root)] == ["run"]
    assert store.load("demo", initial["id"])["nodes"][1]["name"] == "helper"
    git("add", "-A")
    git("commit", "-m", "move")
    assert not store.scan("demo", root)
    assert not store.load("demo")["draft"]
    assert not store.load("another")


def test_privacy_and_errors(repo):
    root, _ = repo
    (root / "private.py").write_text("def hidden(): pass")
    (root / ".codeatlasignore").write_text("private.py")
    (root / "alias.py").symlink_to(root / "private.py")
    (root / "broken.py").write_text("def bad(:")
    (root / "tokens.py").write_text('def token():\n    password="sample_only"')
    store.scan("demo", root)
    snap = store.load("demo")
    assert len(snap["errors"]) == 1
    assert len(snap["nodes"]) == 3
    with pytest.raises(ValueError):
        analyze.source(root, snap["nodes"][-1])


@pytest.mark.parametrize(
    "filename,code",
    [
        ("a.js", "function a(){b()} const b=()=>1;"),
        ("a.ts", "function a():void{b()} function b():number{return 1}"),
        ("a.go", "package main\nfunc a(){ b() }\nfunc b(){}\n"),
        ("a.c", "void a(){b();} void b(){}"),
        ("a.cpp", "void a(){b();} void b(){}"),
        ("a.rs", "fn a(){b();} fn b(){}"),
        ("a.sh", "a() { b; }\nb() { echo yes; }"),
        ("a.lua", "function a() b() end\nfunction b() end"),
    ],
)
def test_languages(filename, code):
    assert connect(parse(filename, code)) == [[filename + ":a", filename + ":b"]]


def test_avoid_ambiguous_calls():
    assert not connect(
        parse("a.py", "def run(): any([])") + parse("b.js", "function any() {}")
    )
    assert not connect(
        parse("a.py", "def run(): b()")
        + parse("b.py", "def b(): pass")
        + parse("c.py", "def b(): pass")
    )
    assert store.cycles([("a", "b"), ("b", "a")]) == {"a"}


def test_otlp(repo):
    root, _ = repo
    store.scan("demo", root)
    end = time.time_ns()
    a = {
        "traceId": "trace",
        "spanId": "1",
        "name": "run",
        "startTimeUnixNano": end - 5000000,
        "endTimeUnixNano": end,
    }
    b = dict(
        a,
        spanId="2",
        parentSpanId="1",
        name="helper",
        startTimeUnixNano=end - 1000000,
        attributes=[{"key": "codeatlas.dwell_ms", "value": {"doubleValue": 0.2}}],
        status={"code": 2},
    )
    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": "demo"}}
                    ]
                },
                "scopeSpans": [{"spans": [a, b, dict(a, name="unknown")]}],
            }
        ]
    }
    client = app.test_client()
    res = client.post("/v1/traces", json=payload)
    assert int(res.json["partialSuccess"]["rejectedSpans"]) == 1
    assert (
        client.post(
            "/v1/traces", json=payload, headers={"Origin": "https://example.com"}
        ).status_code
        == 403
    )
    d = client.get("/api/live?project=demo").json
    assert d["summary"] == {"count": 2, "p95": 5, "total": 6, "dwell": 0.2, "errors": 1}
    assert d["edges"][0][:2] == ["app.py:run", "app.py:helper"]
    assert sum(t for _, t in d["stacks"]) == 5
    assert not telemetry.metrics("other", 1)["nodes"]
    assert client.get("/api/graph?project=demo").json["nodes"]
    assert client.get("/api/graph?project=missing").status_code == 404


def test_budget(repo, monkeypatch):
    root, _ = repo
    store.scan("demo", root)
    monkeypatch.setattr(analyze, "CAP", 0)
    assert analyze.ask("demo", root, store.load("demo")["nodes"][0]) is None
    with store.database() as db:
        assert db.execute("select kind from alerts").fetchone() == ("Model cap",)


def test_queue_and_parser_migration(repo, monkeypatch):
    root, _ = repo
    store.scan("demo", root)
    original = store.parse

    def upgrade(path, text):
        result = original(path, text)
        for n in result:
            n["shape"] = "upgraded"
        return result

    monkeypatch.setattr(store, "parse", upgrade)
    (root / "app.py").write_text(
        (root / "app.py").read_text() + "\n# unchanged functions\n"
    )
    assert not store.scan("demo", root)
    with store.database() as db:
        assert db.execute("select count(*) from queue").fetchone() == (0,)
    (root / "app.py").write_text("def run(): return process()")
    assert len(store.scan("demo", root)) == 1
    with store.database() as db:
        assert db.execute("select node from queue").fetchone() == ("app.py:run",)


def test_watch_save_and_commit(repo, monkeypatch):
    import multiprocessing

    from codeatlas import monitor

    root, git = repo
    monkeypatch.setattr(monitor, "QUIET", 0.25)
    monkeypatch.setattr(analyze, "CAP", 0)
    process = multiprocessing.get_context("fork").Process(target=monitor.watch)
    process.start()

    def wait_until(match):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if match():
                return
            time.sleep(0.05)
        pytest.fail("watcher failed to publish")

    try:
        wait_until(lambda: store.history("demo"))
        for i in range(4):
            (root / "app.py").write_text(f"def test_save(): return {i}")
            time.sleep(0.025)
        wait_until(lambda: store.load("demo")["draft"])
        assert len(store.history("demo")) == 2
        git("commit", "-am", "new")
        wait_until(lambda: not store.load("demo")["draft"])
        assert len(store.history("demo")) == 3
    finally:
        process.terminate()
        process.join(3)


def test_growth():
    rows = [
        (None, None, None, None, size**2, None, None, None, size)
        for size in [10, 20]
        for _ in range(5)
    ]
    assert telemetry.growth(rows) == 2
    assert telemetry.growth(rows[:7]) is None


def edit(root, body):
    (root / "app.py").write_text(body)
    return store.scan("demo", root)


LOOP = "def run():\n    for i in range(5):\n        helper()\n\ndef helper():\n    return 1\n"
FLAT = "def run():\n    return helper()\n\ndef helper():\n    return 1\n"


def test_alert_clears_when_fixed_and_stays_dismissed(repo):
    root, _ = repo
    client = app.test_client()
    store.scan("demo", root)

    def alerts():
        return client.get("/api/live?project=demo").json["alerts"]

    edit(root, LOOP)
    (found,) = alerts()
    assert (found["kind"], found["node"]) == ("Deeper loop nesting", "app.py:run")
    client.post(f"/api/alerts/{found['id']}/dismiss")
    assert not alerts()
    edit(root, LOOP.replace("5", "6"))
    assert not alerts()
    edit(root, FLAT)
    edit(root, LOOP)
    assert len(alerts()) == 1
    edit(root, FLAT)
    assert not alerts()


def test_agent_attribution(repo):
    root, _ = repo
    store.scan("demo", root)
    now = time.time()
    with store.database() as db:
        db.execute(
            "insert into runs values('r','demo','Claude','Fix it',?,null)", (now,)
        )
    edit(root, LOOP)
    by = {n["name"]: n.get("by") for n in store.load("demo")["nodes"]}
    assert by["run"]["agent"] == "Claude" and not by["run"]["sure"]
    assert by["helper"] is None
    with store.database() as db:
        db.execute(
            "insert into touches values('t','demo','app.py',?,'Codex','Other',0)",
            (time.time(),),
        )
    edit(root, FLAT)
    run = store.load("demo")["nodes"][0]
    assert run["by"]["agent"] == "Codex" and run["by"]["sure"]
    # Two agents at once and no recorded edit leaves the author unknown.
    with store.database() as db:
        db.execute("delete from touches")
        db.execute("insert into runs values('s','demo','Codex','Too',?,null)", (now,))
        assert agents.attribution(db, "demo", now, time.time())("app.py") is None
        assert agents.footprint(db, "demo")["Claude"]["reworked"] == 1


def test_agent_sync_reads_t3(repo, tmp_path, monkeypatch):
    root, _ = repo
    path = tmp_path / "t3.sqlite"
    stamp = agents.iso(time.time()) + ".000Z"
    con = sqlite3.connect(path)
    con.executescript("""
    create table projection_projects(project_id,workspace_root);
    create table orchestration_v2_projection_threads(thread_id,title,project_id,updated_at,payload_json);
    create table orchestration_v2_projection_runs(run_id,thread_id,provider_instance_id,requested_at,completed_at,payload_json);
    create table orchestration_v2_projection_turn_items(turn_item_id,thread_id,run_id,type,status,updated_at,payload_json);
    """)
    con.execute("insert into projection_projects values('p',?)", (str(root),))
    for thread, tree in (("a", None), ("b", str(tmp_path / "wt"))):
        con.execute(
            "insert into orchestration_v2_projection_threads values(?,?,'p',?,?)",
            (thread, "Title " + thread, stamp, json.dumps({"worktreePath": tree})),
        )
        con.execute(
            "insert into orchestration_v2_projection_runs values(?,?,'claudeAgent',?,null,'{}')",
            (thread, thread, stamp),
        )
        con.execute(
            "insert into orchestration_v2_projection_turn_items values(?,?,?,'file_change','completed',?,?)",
            (
                thread,
                thread,
                thread,
                stamp,
                json.dumps({"fileName": f"{tree or root}/{thread}.py"}),
            ),
        )
    con.commit()
    con.close()
    monkeypatch.setattr(agents, "T3", path)
    agents.sync()
    agents.sync()
    with store.database() as db:
        assert db.execute(
            "select path,agent,away from touches order by path"
        ).fetchall() == [
            ("a.py", "Claude", 0),
            ("b.py", "Claude", 1),
        ]
        assert db.execute("select id from runs").fetchall() == [("a",)]


def test_remarks_and_settings(repo):
    root, _ = repo
    store.scan("demo", root)
    client = app.test_client()
    body = {
        "project": "demo",
        "node": "run",
        "agent": "claude",
        "text": "Mind the order",
    }
    created = client.post("/api/remarks", json=body)
    assert created.status_code == 201 and created.json["node"] == "app.py:run"
    assert client.post("/api/remarks", json=body | {"node": "nope"}).status_code == 404
    assert (
        client.post(
            "/api/remarks", json=body | {"text": "password='hunter22'"}
        ).status_code
        == 400
    )
    assert client.get("/api/live?project=demo").json["remarks"][0]["agent"] == "Claude"
    client.post(f"/api/remarks/{created.json['id']}/delete")
    assert not client.get("/api/live?project=demo").json["remarks"]
    client.post(
        "/api/settings", json={"project": "demo", "box": "app.py", "layout": "TB"}
    )
    saved = client.post("/api/settings", json={"layout": "condensed"}).json
    assert saved["layouts"]["demo"]["app.py"] == "TB" and saved["layout"] == "condensed"
    assert client.post("/api/settings", json={"layout": "spiral"}).status_code == 400


def test_only_chosen_alerts_interrupt(repo, monkeypatch):
    root, _ = repo
    store.scan("demo", root)
    with store.database() as db:
        store.alert(db, "demo", "Possible secret", "Key", node="app.py:run")
        store.alert(db, "demo", "Churn", "Busy", node="app.py:run")
    sent = []
    monkeypatch.setattr(web.subprocess, "run", lambda cmd, **_: sent.append(cmd))
    payload = {
        "alerts": [
            {
                "status": "firing",
                "labels": {"project": "demo", "kind": k, "node": "app.py:run"},
            }
            for k in ("Possible secret", "Churn")
        ]
    }
    client = app.test_client()
    assert client.post("/api/notify", json=payload).json["sent"] == 1
    assert client.post("/api/notify", json=payload).json["sent"] == 0
    assert len(sent) == 1 and "Possible secret" in sent[0]
    text = client.get("/metrics").text
    assert (
        'codeatlas_alert{project="demo",kind="Churn",node="app.py:run",agent=""} 1'
        in text
    )


def test_roles_and_split_suggestion():
    code = "import sqlite3\n" + "".join(
        f"def {g}{i}():\n    return {g}{(i + 1) % 16}() + {g}{(i + 3) % 16}()\n"
        for g in ("read", "draw")
        for i in range(16)
    )
    nodes = parse("app.py", code + "def save(db):\n    db.execute('x')\n")
    snap = {"id": 1, "nodes": nodes, "edges": connect(nodes)}
    assert roles.classify(nodes[-1], False, False) == ("cylinder", "storage")
    (groups,) = roles.split("split", snap).values()
    for group in groups:
        assert len({n.split(":")[1][:4] for n in group["nodes"]}) == 1
    assert groups == roles.split("other", snap)["app.py"]


def test_timeline_lists_what_each_snapshot_changed(repo):
    root, _ = repo
    store.scan("demo", root)
    with store.database() as db:
        db.execute(
            "insert into runs values('r','demo','Claude','Fix it',?,null)",
            (time.time(),),
        )
    edit(root, LOOP)
    edit(root, "def run():\n    return other()\n\ndef other():\n    return 1\n")
    client = app.test_client()
    first, loop, renamed = client.get("/api/timeline?project=demo").json
    assert not first["nodes"]
    assert loop["nodes"] == [["app.py:run", "changed", "Claude", False]]
    assert renamed["nodes"] == [
        ["app.py:helper", "removed", "Claude", False],
        ["app.py:other", "added", "Claude", False],
        ["app.py:run", "changed", "Claude", False],
    ]
    assert renamed["added"] == [["app.py:run", "app.py:other"]]
    assert renamed["removed"] == [["app.py:run", "app.py:helper"]]
    # The second read comes from the stored differences.
    assert client.get("/api/timeline?project=demo").json == [first, loop, renamed]
    with store.database() as db:
        assert db.execute("select count(*) from steps").fetchone() == (2,)


def test_source_matches_the_snapshot(repo):
    root, _ = repo
    store.scan("demo", root)
    first = store.load("demo")["id"]
    edit(root, LOOP)
    draft = store.load("demo")["id"]
    client = app.test_client()

    def read(sid, node="app.py:run"):
        return client.get(f"/api/source?project=demo&id={sid}&node={node}").json

    assert read(draft)["code"].startswith("def run():\n    for i")
    assert read(first)["code"] == "def run():\n    return helper()"
    edit(root, 'def run():\n    password = "sample_only"\n')
    lost = read(draft)
    assert lost["code"] is None and "never committed" in lost["reason"]
    hidden = read(store.load("demo")["id"])
    assert hidden["code"] is None and "secret" in hidden["reason"]


def test_unexplained_change_outranks_an_older_agent_edit(repo):
    root, _ = repo
    store.scan("demo", root)
    with store.database() as db:
        db.execute(
            "insert into touches values('t','demo','app.py',?,'Codex','Old',0)",
            (time.time() - 86400,),
        )
        # Only changes seen after the first scan have a known time.
        db.execute("update snapshots set ts=ts-60")
    edit(root, LOOP)
    nodes = app.test_client().get("/api/graph?project=demo").json["nodes"]
    by = {n["name"]: n["by"]["agent"] for n in nodes}
    assert by == {"run": "", "helper": "Codex"}


def test_code_older_than_the_first_scan_keeps_its_recorded_author(repo):
    root, _ = repo
    (root / "app.py").write_text(LOOP)
    with store.database() as db:
        db.execute(
            "insert into touches values('t','demo','app.py',?,'Codex','Old',0)",
            (time.time() - 86400 * 3,),
        )
    store.scan("demo", root)
    nodes = app.test_client().get("/api/graph?project=demo").json["nodes"]
    assert {n["by"]["agent"] for n in nodes} == {"Codex"}
