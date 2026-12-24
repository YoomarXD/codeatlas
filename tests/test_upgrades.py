"""Cross-check the dashboard, worker and MCP against the same local data."""

import json
import subprocess

import pytest

from codeatlas import analyze, findings, insight, layers, monitor, store
from codeatlas.web import app


@pytest.fixture
def sample(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    monkeypatch.setattr(store, "HOME", tmp_path / "state")
    store.init()
    (store.HOME / "projects.json").write_text(json.dumps({"Sample": str(root)}))
    calls = []

    def complete(project, prompt, wanted):
        calls.append(prompt)
        return {
            k: "high" if k == "confidence" else f"{k} result {len(calls)}"
            for k in wanted
        }

    monkeypatch.setattr(analyze, "complete", complete)
    return root, calls, app.test_client()


def test_levels_and_notes_follow_dependencies(sample):
    root, calls, client = sample
    text = "def run(): return middle()\ndef middle(): return leaf()\ndef leaf(): return 1\n"
    text += "".join(f"def other{i}(): return {i}\n" for i in range(30))
    path = root / "app.py"
    path.write_text(text)
    store.scan("Sample", root)

    def level(path):
        return client.post("/api/sketch?project=Sample", json={"path": path}).json

    blocks = level([])
    assert len(calls) == 1 and 5 <= len(blocks) <= 10
    assert {n for b in blocks for n in b["ids"]} == {
        n["id"] for n in store.load("Sample")["nodes"]
    }
    part = level(blocks[0]["path"])
    assert len(calls) == 2 and part
    store.init()
    assert level([]) == blocks and level(blocks[0]["path"]) == part and len(calls) == 2

    def note(force=False):
        return client.post(
            "/api/explain?project=Sample", json={"node": "app.py:run", "force": force}
        ).json

    assert note() == {"skipped": True}
    first = note(True)
    assert first == note() and len(calls) == 3
    (root / "unrelated.py").write_text("def separate(): pass\n")
    store.scan("Sample", root)
    assert note() == first and len(calls) == 3
    path.write_text(text.replace("leaf(): return 1", "leaf(): return 99"))
    store.scan("Sample", root)
    with store.database() as db:
        assert db.execute("select 1 from queue where node='app.py:run'").fetchone()
    assert note(True) != first
    monitor.enrich(store.projects())
    assert len([p for p in calls if "def run()" in p]) == 2
    path.write_text(text)
    store.scan("Sample", root)
    assert note(True) == first


def test_cycle_fingerprints_do_not_depend_on_traversal_order():
    nodes = [{"id": i, "version": i} for i in "abcd"]
    edges = [("a", "b"), ("b", "c"), ("c", "b"), ("c", "d")]
    versions = insight.versions({"nodes": nodes, "edges": edges})
    assert versions == insight.versions({"nodes": nodes[::-1], "edges": edges[::-1]})
    nodes[-1]["version"] = "changed"
    new = insight.versions({"nodes": nodes, "edges": edges})
    assert all(new[k] != v for k, v in versions.items())


def test_feedback_and_mcp(sample):
    root, _, client = sample
    (root / "app.py").write_text("def a(): return 1\ndef b(): return 1\n")
    store.scan("Sample", root)
    with store.database() as db:
        for key in ["app.py:a", "app.py:b"]:
            store.alert(db, "Sample", "Churn", "Busy", node=key)

    def call(tool, **params):
        response = client.post(
            "/api/voice/call",
            json={"tool": tool, "arguments": {"project": "Sample", **params}},
        ).json
        assert response["ok"], response
        return response["text"]

    rows = json.loads(call("list_findings"))["findings"]
    f = next(r for r in rows if r["kind"] == "Churn")
    call("mute_finding", id=f["id"], reason="irrelevant", note="temporary")
    live = client.get("/api/live?project=Sample").json
    assert len(live["alerts"]) == len(live["muted"]) == 1
    assert live["rules"][0]["note"] == "temporary"
    call("unmute_finding", feedback=live["rules"][0]["id"])
    call("mute_finding", id=f["id"], reason="wrong")
    assert len(json.loads(call("list_findings", muted=True))["findings"]) == 2
    assert not client.get("/api/projects").json["attention"]
    assert 'kind="Churn"' not in client.get("/metrics").text
    call("mute_finding", id="Uncalled|app.py:a", reason="irrelevant", scope="project")
    assert len(client.get("/api/live?project=Sample").json["muted"]) == 4


def test_secret_resurfaces_on_code_or_sharing_change(sample):
    root, _, client = sample
    subprocess.run(["git", "init", "-q", root], check=True)
    path = root / "app.py"

    def write(value):
        path.write_text(f"def login():\n    password = '{value}'\n")
        store.scan("Sample", root)

    def alerts():
        return client.get("/api/live?project=Sample").json["alerts"]

    def quiet():
        findings.mute("Sample", {"id": alerts()[0]["id"], "reason": "irrelevant"})
        assert not alerts()

    write("notarealpassword1")
    quiet()
    write("notarealpassword2")
    quiet()
    subprocess.run(
        ["git", "-C", root, "remote", "add", "origin", "https://example.invalid/demo"],
        check=True,
    )
    assert alerts()[0]["kind"] == "Possible secret"
    assert (
        client.post(
            "/api/findings?project=Sample",
            json={"id": 1, "reason": "wrong", "note": "password = 'hunter2hunter2'"},
        ).status_code
        == 400
    )


def test_additions_are_not_the_baseline(sample):
    root, _, _ = sample
    path = root / "app.py"

    def packages(text):
        path.write_text(text)
        store.scan("Sample", root)
        layers.survey("Sample", root, "libraries")
        return {n["name"]: n for n in layers.drawn("Sample")["nodes"]}

    assert "added" not in packages("import flask\ndef run(): pass\n")["flask"]
    with store.database() as db:
        db.execute(
            "insert into touches values(1,'Sample','app.py',strftime('%s','now')+0,'Codex','thread',0)"
        )
    text = "import flask, requests\ndef run(): pass\n"
    entry = packages(text)["requests"]["added"]
    assert entry["agent"] == "Codex" and packages(text)["requests"]["added"] == entry


def test_settings_and_chart_links(sample):
    from pathlib import Path

    from codeatlas import web
    from codeatlas.adapters import voice

    root, _, client = sample
    (root / "app.py").write_text("def run(): pass\n")
    store.scan("Sample", root)
    for body in (
        {"layer": "explainer", "on": True},
        {"sketchDepth": "next"},
        {"spotCount": 4},
    ):
        assert client.post("/api/settings", json=body).status_code == 200
    store.init()
    saved = store.settings()
    assert (
        saved["layers"]["explainer"]
        and saved["sketchDepth"] == "next"
        and saved["spotCount"] == 4
    )
    assert client.post("/api/settings", json={"spotCount": 0}).status_code == 400
    assert set(voice.VIEWS) == set(web.VIEWS)
    with store.database() as db:
        store.alert(db, "Sample", "Latency regression", "Regression", node="app.py:run")
    assert 'title="run() in Sample: slower"' in client.get("/metrics").text
    dashboard = json.loads(
        (
            Path(__file__).resolve().parents[1] / "desktop/dashboards/numbers.json"
        ).read_text()
    )
    panels = {p["id"]: p for p in dashboard["panels"]}
    assert all(panels[i]["timeFrom"] == "7d" for i in (3, 4))
    assert "fields.node" in json.dumps(panels[1]) and "fields.project" in json.dumps(
        panels[1]
    )


def test_cross_project_scope_and_secret_guard(sample):
    root, _, client = sample
    other = root.parent / "other"
    other.mkdir()
    (store.HOME / "projects.json").write_text(
        json.dumps({"Sample": str(root), "Other": str(other)})
    )
    for project, path in [("Sample", root), ("Other", other)]:
        (path / "app.py").write_text("def login():\n    password='longfakevalue2'\n")
        store.scan(project, path)
        with store.database() as db:
            store.alert(db, project, "Churn", "Busy", node="app.py:login")

    def live(project):
        return client.get("/api/live?project=" + project).json

    for f in live("Sample")["alerts"]:
        findings.mute(
            "Sample", {"id": f["id"], "reason": "irrelevant", "scope": "private"}
        )
    assert not live("Other")["alerts"]
    assert len(live("Other")["muted"]) == 2
    (other / "app.py").write_text("def login():\n    password='differentfakevalue'\n")
    store.scan("Other", other)
    assert live("Other")["alerts"][0]["kind"] == "Possible secret"


def test_budget_reports_the_next_slot_without_calling_model(sample, monkeypatch):
    import time

    root, _, client = sample
    (root / "app.py").write_text("def run(): return 1\n")
    store.scan("Sample", root)
    monkeypatch.setattr(analyze, "CAP", 1)
    monkeypatch.setattr(analyze, "complete", lambda *_: None)
    with store.database() as db:
        db.execute("insert into budget values(?,?,?)", (time.time(), "Sample", "small"))
    result = client.post("/api/sketch?project=Sample", json={"path": []})
    assert result.status_code == 422 and "next slot opens" in result.json["error"]
