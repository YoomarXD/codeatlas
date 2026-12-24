"""The adapters, and the promise that the core works without them."""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from werkzeug.serving import make_server

from codeatlas import layers, store
from codeatlas.structure import connect, parse
from codeatlas.web import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path, monkeypatch):
    """Write files, map them, and return what the adapters drew."""
    monkeypatch.setattr(store, "HOME", tmp_path / "data")
    store.init()
    roots = {"demo": tmp_path / "demo"}

    if "ghidra" in layers.installed():
        layers.installed()["ghidra"].open.clear()

    def build(files, name="demo"):
        root = roots.setdefault(name, tmp_path / name.replace(" ", "-"))
        for path, text in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        (store.HOME / "projects.json").write_text(
            json.dumps({k: str(v) for k, v in roots.items()})
        )
        return scan(name)

    def scan(name="demo"):
        root = roots[name]
        reader = layers.reader(root)
        inv = store.inventory(root, suffixes=reader.suffixes if reader else ())
        store.scan(name, root, inv, reader)
        layers.survey(name, root)
        drawn = layers.drawn(name)
        return {n["id"]: n for n in drawn["nodes"]}, {
            (a, b): what for a, b, what, *_ in drawn["edges"]
        }

    build.root = roots["demo"]
    build.scan = scan
    return build


def test_core_works_with_no_adapters(tmp_path):
    """Delete the whole folder, and scanning, serving and drawing still work."""
    package = tmp_path / "copy/codeatlas"
    shutil.copytree(ROOT / "codeatlas", package)
    shutil.rmtree(package / "adapters")
    root = tmp_path / "demo"
    root.mkdir()
    (root / "app.py").write_text(
        "def run():\n    return helper()\ndef helper(): pass\n"
    )
    code = f"""
import json
from codeatlas import layers, store, web
from pathlib import Path
store.init()
(store.HOME / "projects.json").write_text(json.dumps({{"demo": {str(root)!r}}}))
store.scan("demo", Path({str(root)!r})); layers.survey("demo", Path({str(root)!r}))
client = web.app.test_client()
graph = client.get("/api/graph?project=demo").json
assert len(graph["nodes"]) == 2 and graph["layers"]["nodes"] == []
assert client.get("/api/live?project=demo").json["parts"] == {{}}
assert client.get("/api/projects").json["adapters"] == []
print("fine")
"""
    env = {**os.environ, "CODEATLAS_HOME": str(tmp_path / "data")}
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path / "copy",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.stdout.strip() == "fine", done.stderr


def test_an_adapter_can_be_switched_off_or_fail_alone(project, monkeypatch):
    nodes, _ = project(
        {"app.py": "import flask\ndef run(): open('data.csv')\n", "data.csv": "1"}
    )
    assert {n["layer"] for n in nodes.values()} == {"libraries", "resources"}
    client = app.test_client()
    client.post("/api/settings", json={"adapter": "libraries", "on": False})
    graph = client.get("/api/graph?project=demo").json
    assert {n["layer"] for n in graph["layers"]["nodes"]} == {"resources"}
    assert client.get("/api/box?project=demo&id=@lib/flask").status_code == 404
    client.post("/api/settings", json={"adapter": "libraries", "on": True})

    def broken(place):
        raise RuntimeError

    monkeypatch.setattr(layers.installed()["libraries"], "map", broken)
    nodes, _ = project.scan()
    assert "@lib/flask" in nodes and "@file/data.csv" in nodes
    assert (
        client.post("/api/settings", json={"adapter": "nope", "on": True}).status_code
        == 400
    )
    assert (
        client.post("/api/settings", json={"layer": "arrows", "on": "yes"}).status_code
        == 400
    )
    saved = client.post("/api/settings", json={"layer": "arrows", "on": False}).json
    assert saved["layers"] == {"arrows": False}


def test_game_assets_follow_scenes_and_code(project):
    nodes, edges = project(
        {
            "project.godot": '[application]\nrun/main_scene="res://menu.tscn"\n',
            "menu.tscn": '[gd_scene format=3 uid="uid://abc1"]\n[ext_resource path="res://Menu.cs"]\n'
            '[ext_resource path="res://art/logo.png"]\n',
            "Menu.cs": 'class Menu { void Open() { GD.Load<PackedScene>("res://cell/cell.tscn"); } }',
            "player.gd": 'func hit():\n\tplay(preload("res://sfx/hit.wav"))\n\tgo("uid://abc1")\n',
            "cell/cell.tscn": "[gd_scene format=3]\n",
            "art/logo.png": "x",
            "art/unused.png": "x",
            "sfx/hit.wav": "x",
        }
    )
    assert nodes["@file/art/logo.png"]["kind"] == "image"
    assert "@file/art/unused.png" not in nodes
    assert edges["@file/project.godot", "@file/menu.tscn"] == "loads"
    assert edges["@file/menu.tscn", "Menu.cs"] == "contains"
    assert ("@file/menu.tscn", "@file/art/logo.png") in edges
    assert ("Menu.cs:Menu.Open", "@file/cell/cell.tscn") in edges
    assert ("player.gd:hit", "@file/sfx/hit.wav") in edges
    assert ("player.gd:hit", "@file/menu.tscn") in edges


def test_unity_guids(project):
    a, b = "a" * 32, "b" * 32
    nodes, edges = project(
        {
            "ProjectSettings/EditorBuildSettings.asset": "  - path: Assets/Main.unity\n",
            "Assets/Main.unity": f"m_Script: {{fileID: 1, guid: {a}, type: 3}}\nmesh: {{guid: {b}}}\n",
            "Assets/Hero.cs": "class Hero { void Update() {} }",
            "Assets/Hero.cs.meta": f"guid: {a}\n",
            "Assets/hero.fbx": "x",
            "Assets/hero.fbx.meta": f"guid: {b}\n",
        }
    )
    assert nodes["@file/Assets/hero.fbx"]["kind"] == "model"
    assert ("@file/Assets/Main.unity", "Assets/Hero.cs") in edges
    assert ("@file/Assets/Main.unity", "@file/Assets/hero.fbx") in edges


def test_databases_services_and_files_elsewhere(project):
    nodes, edges = project(
        {
            "app.py": "import psycopg2\nimport requests\n"
            "def save(): psycopg2.connect('postgres://me:hunter2@db.local/shop')\n"
            "def pay():\n    # see https://docs.example.org/x\n    requests.post('https://api.stripe.com/v1')\n"
            "def log(home): open(home / 'events.jsonl')\n",
            "tests/test_app.py": "def test_pay(): fetch('https://fake.host.io')\n",
        }
    )
    assert edges["app.py:save", "@db/PostgreSQL"]
    assert edges["app.py:pay", "@host/api.stripe.com"] == "calls"
    assert edges["app.py:log", "@files/events.jsonl"] == "opens"
    assert "@host/docs.example.org" not in nodes and "@host/fake.host.io" not in nodes
    assert "hunter2" not in json.dumps(list(nodes.values()))


def test_only_mapped_media_is_served(project):
    project(
        {
            "app.py": "def run(): show('logo.svg')\n",
            "logo.svg": "<svg/>",
            "other.svg": "<svg/>",
        }
    )
    client = app.test_client()
    shown = client.get("/api/resources/file?project=demo&node=@file/logo.svg")
    assert (
        shown.data == b"<svg/>"
        and "sandbox" in shown.headers["Content-Security-Policy"]
    )
    for node in ("@file/other.svg", "@file/../data/projects.json", "app.py"):
        assert (
            client.get(
                "/api/resources/file", query_string={"project": "demo", "node": node}
            ).status_code
            == 404
        )


def test_file_contents_without_private_values(project):
    project(
        {
            "app.py": "def run():\n    open('conf/app.yaml')\n    open('data.db')\n    open('key.toml')\n    load('ship.gltf')\n",
            "conf/app.yaml": "name: shop\napi_key: abc123\nurl: postgres://me:hunter2@db/x\nauthor: Bob\n",
            "key.toml": "k = '-----BEGIN PRIVATE KEY-----'\n",
            "ship.gltf": '{"buffers": [{"uri": "ship.bin"}]}',
            "ship.bin": "123",
            "other.bin": "456",
        }
    )
    with sqlite3.connect(project.root / "data.db") as db:
        db.execute("create table orders(id, name)")
        db.execute("insert into orders values(1, 'tea')")
    project.scan()
    client = app.test_client()

    def text(path):
        return client.get(
            "/api/resources/text",
            query_string={"project": "demo", "node": f"@file/{path}"},
        ).json

    shown = text("conf/app.yaml")
    assert (shown["language"], shown["hidden"]) == ("yaml", 2)
    assert "name: shop" in shown["text"] and "author: Bob" in shown["text"]
    assert "abc123" not in shown["text"] and "hunter2" not in shown["text"]
    assert text("key.toml")["text"] is None
    assert text("data.db")["text"] == "-- 1 row\nCREATE TABLE orders(id, name);"

    def model(**more):
        return client.get(
            "/api/resources/file",
            query_string={"project": "demo", "node": "@file/ship.gltf", **more},
        )

    # A model gets the files it names, and no others.
    assert model().status_code == 200 and model(beside="ship.bin").data == b"123"
    assert model(beside="other.bin").status_code == 404
    assert model(beside="../demo/app.py").status_code == 404


def test_installed_code_is_never_the_projects_own(project):
    site = "myenv/lib/python3.12/site-packages"
    nodes, _ = project(
        {
            "app.py": "import click\nimport StringIO\nimport distutils\nimport imp\nfrom flat import go\n"
            "def run(): click.echo(go())\n",
            "myenv/pyvenv.cfg": "version = 3.12",
            f"{site}/click/__init__.py": "def echo(x): pass\n",
            f"{site}/pip/_vendor/idna.py": "import dummy_threading\ndef a(): pass\n",
            # Packages that were installed right next to the code have their record beside them.
            "flat/__init__.py": "def go(): pass\n",
            "flat-1.0.dist-info/RECORD": "flat/__init__.py,sha256=x,9\nflat-1.0.dist-info/RECORD,,\n",
        }
    )
    assert {n["path"] for n in store.load("demo")["nodes"]} == {"app.py"}
    boxes = {n["name"] for n in nodes.values() if n["kind"] == "library"}
    assert boxes == {"click", "flat"}
    # The environment has a name of its own, and its source is still found.
    assert nodes["@lib/click"]["source"].endswith("site-packages/click")


def test_other_projects_open_in_place(project):
    project(
        {"lib/tools.py": "def shared():\n    return part()\ndef part(): pass\n"},
        name="Tool Box",
    )
    box = store.projects()["Tool Box"]
    nodes, edges = project({"run.sh": f"go() {{\n  python {box}/lib/tools.py\n}}\n"})
    assert nodes["@project/Tool Box"]["side"]
    assert ("run.sh:go", "@project/Tool Box/lib/tools.py") in edges
    client = app.test_client()
    level = client.get("/api/box?project=demo&id=@project/Tool Box").json
    ids = {n["id"] for n in level["nodes"]}
    assert "@project/Tool Box/lib/tools.py:shared" in ids and level["whole"]
    assert level["edges"][0][:2] == [
        "@project/Tool Box/lib/tools.py:shared",
        "@project/Tool Box/lib/tools.py:part",
    ]
    query = {"project": "demo", "node": "@project/Tool Box/lib/tools.py:part"}
    assert (
        client.get("/api/box/source", query_string=query).json["code"]
        == "def part(): pass"
    )


def test_library_opens_to_the_used_parts(project):
    site = ".venv/lib/python3.12/site-packages"
    nodes, edges = project(
        {
            f"{site}/tinyweb/__init__.py": "from .core import App\n",
            f"{site}/tinyweb/core.py": "class App:\n    def __init__(self): self.go()\n    def go(self): pass\n"
            "def helper(): pass\ndef unused(): helper()\n",
            f"{site}/tinyweb-2.1.dist-info/METADATA": "",
            "app.py": "import os\nimport tinyweb\nfrom tinyweb import App, mystery\nimport tools\n"
            "def run():\n    App()\n    tinyweb.helper()\n    mystery(os)\n",
            "tools.py": "def x(): pass\n",
        }
    )
    assert [i for i in nodes if i.startswith("@lib")] == ["@lib/tinyweb"]
    box = nodes["@lib/tinyweb"]
    assert (
        box["parts"] == ["App", "helper", "mystery"]
        and ["Version", "2.1"] in box["facts"]
    )
    assert edges["app.py:run", "@lib/tinyweb:App"] == "uses"
    client = app.test_client()
    used = client.get("/api/box?project=demo&id=@lib/tinyweb").json
    assert {n["name"] for n in used["nodes"]} == {"App.__init__", "helper", "mystery"}
    assert ["app.py:run", "@lib/tinyweb/core.py:helper", "uses", False] in used["links"]
    whole = client.get("/api/box?project=demo&id=@lib/tinyweb&whole=1").json
    assert {n["name"] for n in whole["nodes"] if not n.get("used")} == {
        "App.go",
        "unused",
    }
    query = {"project": "demo", "node": "@lib/tinyweb/core.py:unused"}
    assert (
        client.get("/api/box/source", query_string=query).json["code"]
        == "def unused(): helper()"
    )


def test_odoo_is_not_a_folder_that_happens_to_share_its_name(project):
    nodes, edges = project(
        {
            "odoo/addons/shop/__init__.py": "",
            "odoo/addons/shop/__manifest__.py": "{'data': ['views/form.xml']}",
            "odoo/addons/shop/views/form.xml": "<odoo/>",
            "odoo/addons/shop/models.py": "from odoo import models\nfrom odoo.addons.shop.tools import tidy\n"
            "class Shop(models.Model):\n    def go(self): tidy(models.Model)\n",
            "odoo/addons/shop/tools.py": "def tidy(x): pass\n",
            "odoo/addons/shop/static/src/a.js": 'import { registry } from "@web/core/registry";\nfunction f() { registry.category("x"); }\n',
            "site/services/deep/odoo.py": "def client(): pass\n",
        }
    )
    assert [i for i in nodes if i.startswith("@lib")] == ["@lib/odoo"]
    assert "models.Model" in nodes["@lib/odoo"]["parts"]
    assert (
        "odoo/addons/shop/static/src/a.js:f",
        "@lib/odoo:registry.category",
    ) in edges
    assert (
        "odoo/addons/shop/__manifest__.py",
        "@file/odoo/addons/shop/views/form.xml",
    ) in edges


COMPOSE = """
services:
  web:
    build: ./web
    container_name: shop-web
    environment:
      DB_HOST: db
      DB_USER: cache
      API_URL: http://worker:9000
      API_KEY: do-not-show
    depends_on: [cache]
  worker: {build: {context: ./worker}}
  db: {image: "postgres:16", ports: ["127.0.0.1:5433:5432"]}
  cache: {image: "redis:7"}
"""


def test_compose_services_hold_their_code_and_report_status(project, monkeypatch):
    pytest.importorskip("yaml")
    from codeatlas.adapters import docker

    nodes, edges = project(
        {
            "compose.yaml": COMPOSE,
            "web/app.py": "import psycopg2, requests\ndef save(): psycopg2.connect()\n"
            "def ask(): requests.get('http://worker:9000/x')\n",
            "worker/main.py": "def work(): connect('http://127.0.0.1:5433')\n",
        }
    )
    assert nodes["@docker/web"]["holds"] == ["web"]
    assert (nodes["@docker/db"]["kind"], nodes["@docker/db"]["shape"]) == (
        "database",
        "cylinder",
    )
    assert edges["@docker/web", "@docker/db"] == "talks to"
    assert edges["@docker/web", "@docker/worker"] == "talks to"
    # DB_USER is called cache too, but only depends_on makes this link.
    assert edges["@docker/web", "@docker/cache"] == "depends on"
    # The code's own database and address are these containers, so there is one node for each.
    assert ("web/app.py:save", "@docker/db") in edges and "@db/PostgreSQL" not in nodes
    assert ("web/app.py:ask", "@docker/worker") in edges
    assert ("worker/main.py:work", "@docker/db") in edges
    assert "do-not-show" not in json.dumps(list(nodes.values()))

    file = str(project.root / "compose.yaml")
    rows = [
        [
            "web",
            str(project.root),
            file,
            "shop-web",
            "running",
            "Up 3 days (unhealthy)",
        ],
        ["worker", str(project.root), file, "w-1", "running", "Up 2 hours"],
        [
            "worker",
            str(project.root),
            file,
            "w-2",
            "exited",
            "Exited (1) 5 minutes ago",
        ],
        ["db", "/elsewhere", "/elsewhere/compose.yaml", "x", "running", "Up 1 day"],
    ]
    monkeypatch.setattr(docker.ADAPTER, "containers", lambda: rows)
    monkeypatch.setattr(docker.shutil, "which", lambda _: "docker")
    parts = app.test_client().get("/api/live?project=demo").json["parts"]
    assert parts["@docker/web"] == {"tone": "bad", "text": "Unhealthy"}
    assert parts["@docker/worker"] == {"tone": "bad", "text": "Crashed, 2×"}
    assert parts["@docker/db"]["text"] == "Not running"


def index(root, files, functions, calls=(), missed=()):
    """A CodeGraph index with the tables and columns of version 1.6."""
    from hashlib import sha256

    (root / ".codegraph").mkdir(exist_ok=True)
    file = root / ".codegraph/codegraph.db"
    file.unlink(missing_ok=True)
    db = sqlite3.connect(file)
    db.executescript("""
    create table files(path text primary key, content_hash text);
    create table nodes(id text primary key, kind text, name text, qualified_name text, file_path text,
      start_line int, end_line int, start_column int, end_column int);
    create table edges(id integer primary key, source text, target text, kind text, metadata text);
    create table unresolved_refs(from_node_id text, reference_name text, reference_kind text);
    """)
    for path in files:
        db.execute(
            "insert into files values(?,?)",
            (path, sha256((root / path).read_bytes()).hexdigest()),
        )
    for row in functions:
        db.execute("insert into nodes values(?,?,?,?,?,?,?,?,?)", row)
    for a, b in calls:
        db.execute(
            "insert into edges(source,target,kind,metadata) values(?,?,'calls','{}')",
            (a, b),
        )
    for a, name in missed:
        db.execute("insert into unresolved_refs values(?,?,'calls')", (a, name))
    db.commit()
    db.close()


def test_codegraph_index_is_used_first(project, monkeypatch):
    python = "class A:\n    @cache\n    def go(self, b):\n        b.stop()\n\ndef stop(): pass\n"
    java = "package d;\nclass M { void run() { halt(); } void halt() {} }\n"
    project({"a.py": python, "M.java": java})
    before = {n["id"]: n for n in store.load("demo")["nodes"]}
    assert set(before) == {"a.py:A.go", "a.py:stop"}

    def build():
        index(
            project.root,
            ["a.py", "M.java"],
            [
                ("c", "class", "A", "A", "a.py", 1, 4, 0, 16),
                ("1", "method", "go", "A::go", "a.py", 3, 4, 4, 16),
                ("2", "function", "stop", "stop", "a.py", 6, 6, 0, 16),
                ("n", "namespace", "d", "d", "M.java", 1, 1, 0, 10),
                ("3", "method", "run", "d::M::run", "M.java", 2, 2, 10, 32),
                ("4", "method", "halt", "d::M::halt", "M.java", 2, 2, 33, 47),
            ],
            [("1", "2"), ("3", "4")],
            [("1", "print")],
        )

    build()
    parsed = []
    monkeypatch.setattr(
        store, "parse", lambda path, text: parsed.append(path) or parse(path, text)
    )
    project.scan()
    snap = store.load("demo")
    nodes = {n["id"]: n for n in snap["nodes"]}
    assert not parsed
    assert nodes["a.py:A.go"]["version"] == before["a.py:A.go"]["version"]
    assert ["a.py:A.go", "a.py:stop"] in snap["edges"] and [
        "M.java:M.run",
        "M.java:M.halt",
    ] in snap["edges"]
    assert nodes["a.py:A.go"]["external"] == ["print"]
    # A new language in the index, or a new reader, is not a change to the code.
    client = app.test_client()
    assert not any(s["nodes"] for s in client.get("/api/timeline?project=demo").json)
    source = client.get(
        f"/api/source?project=demo&id={snap['id']}&node=M.java:M.halt"
    ).json
    assert source["code"] is None

    # Behind on one file: the core parser takes that one, and Java keeps what was known.
    (project.root / "a.py").write_text(python + "def more(): stop()\n")
    (project.root / "M.java").write_text(java + "// later\n")
    project.scan()
    snap = store.load("demo")
    assert parsed == ["a.py"]
    assert {n["name"] for n in snap["nodes"]} == {
        "A.go",
        "stop",
        "more",
        "M.run",
        "M.halt",
    }


def test_new_parser_languages_do_not_look_like_changes(project):
    project({"a.py": "def x(): pass\n"})
    with store.database() as db:
        import zlib

        row, body = db.execute("select id,body from snapshots").fetchone()
        old = json.loads(zlib.decompress(body))
        del old["languages"]
        db.execute(
            "update snapshots set body=? where id=?",
            (zlib.compress(json.dumps(old).encode()), row),
        )
    project({"B.cs": "class B { void Go() { Stop(); } void Stop() {} }"})
    snap = store.load("demo")
    assert snap["edges"] == [["B.cs:B.Go", "B.cs:B.Stop"]]
    client = app.test_client()
    assert not any(s["nodes"] for s in client.get("/api/timeline?project=demo").json)
    assert not any(
        n["status"] or n["churn"]
        for n in client.get("/api/graph?project=demo").json["nodes"]
        if n["path"] == "B.cs"
    )


@pytest.mark.parametrize(
    "filename,code",
    [
        ("A.cs", "class A { void a() { b(); } void b() {} } class B { void b() {} }"),
        ("A.cs", "class A { void a() { new b(); } } class b { public b() {} }"),
        ("a.gd", "func a():\n\tself.b()\nfunc b():\n\tpass\n"),
    ],
)
def test_game_languages(filename, code):
    (edge,) = connect(parse(filename, code))
    assert edge[0].endswith("a") and re.split("[.:]", edge[1])[-1] == "b"


EXPORT = {
    "project": "demo",
    "program": "Game_EP1.exe-0a1b2c",
    "language": "x86:LE:32:default",
    "path": "/game.exe",
    "functions": [
        ["00401000", "CellGame_Update", 32, 0],
        ["00401100", "CellGame_Draw", 32, 0],
        ["00401200", "CellGame_Stop", 32, 0],
        ["00401300", "FUN_00401300", 64, 0],
        ["00520000", "thunk_FUN_00401300", 5, 1],
    ],
    "calls": [["00401000", "00401100"], ["00401100", "00401300"]],
}


def test_binary_names_follow_ghidra(project):
    from codeatlas.adapters import ghidra

    ghidra.folder().mkdir(parents=True)
    file = ghidra.folder() / "Game.json"
    file.write_text(json.dumps(EXPORT))
    nodes, edges = project(
        {
            "Cell.cs": "class Cell {\n  // ghidra EP1 0x00401310 - speed\n  void Speed() {}\n"
            "  void Draw() { const uint Id = 0x00401320; /* 0x00401100 */ }\n}\n"
        }
    )
    box = "@bin/Game_EP1.exe-0a1b2c"
    assert nodes[box]["name"] == "Game_EP1.exe" and nodes[box]["partial"]
    # Inside a function counts only where the line speaks of Ghidra. A bare number has to be exact.
    assert {b for a, b in edges if b.startswith(box)} == {
        f"{box}:401300",
        f"{box}:401100",
    }
    assert ("Cell.cs:Cell.Speed", f"{box}:401300") in edges
    client = app.test_client()

    def names(**extra):
        level = client.get(
            "/api/box", query_string={"project": "demo", "id": box, **extra}
        ).json
        return {n["name"]: n for n in level["nodes"]}, level

    used, level = names()
    assert set(used) == {"CellGame_Draw", "FUN_00401300"}
    assert [
        "Cell.cs:Cell.Speed",
        f"{box}/Unnamed/0040:401300",
        "rebuilt from",
        False,
    ] in level["links"]
    assert len(names(whole=1)[0]) == 5
    first = client.get("/api/live?project=demo").json["parts"][box]

    # The script in the Ghidra window appends each rename. The last one for an address wins.
    file.with_suffix(".renames").write_text(
        "00401300\tCellGame_Maybe\n00401300\tCellGame_Grow\n"
    )
    live = client.get("/api/live?project=demo").json["parts"][box]
    assert live["stamp"] != first["stamp"] and live["text"] == "1 named this hour"
    grown = names()[0]["CellGame_Grow"]
    assert grown["path"] == f"{box}/CellGame" and grown["fresh"]
    assert (
        client.get("/api/live?project=demo").json["parts"][box]["stamp"]
        == live["stamp"]
    )
    # A restart reads the same names again without calling them new.
    ghidra.ADAPTER.open.clear()
    assert (
        client.get("/api/live?project=demo").json["parts"][box]["text"]
        == "1 named this hour"
    )
    assert "CellGame_Grow" in names()[0]


def test_names_from_a_running_server(project):
    """Speaks the protocol of pyghidra-mcp, and only ever asks."""
    from codeatlas.adapters import ghidra

    asked = []

    class Server(BaseHTTPRequestHandler):
        def do_POST(self):
            q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            asked.append(q.get("params", {}).get("name") or q["method"])
            symbols = [
                {
                    "address": "00401000",
                    "name": "CellGame_Update",
                    "namespace": "Global",
                },
                {
                    "address": "00401300",
                    "name": "Grow",
                    "namespace": "Cell (GhidraClass)",
                },
            ]
            text = {
                "search_symbols_by_name": {"symbols": symbols},
                "decompile_function": {"code": "int x;"},
            }
            result = {
                "content": [{"type": "text", "text": json.dumps(text.get(asked[-1]))}]
            }
            body = "data: " + json.dumps(
                {"jsonrpc": "2.0", "id": q.get("id"), "result": result}
            )
            self.send_response(200)
            self.send_header("mcp-session-id", "s")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ghidra.folder().mkdir(parents=True)
    (ghidra.folder() / "Game.json").write_text(json.dumps(EXPORT))
    url = f"http://127.0.0.1:{server.server_port}/mcp"
    (ghidra.folder() / "servers.json").write_text(json.dumps({EXPORT["program"]: url}))
    project({"a.py": "def x(): pass\n"})
    client = app.test_client()
    client.get("/api/live?project=demo")
    (binary,) = ghidra.ADAPTER.binaries("demo")
    deadline = time.monotonic() + 5
    while not binary.reachable and time.monotonic() < deadline:
        time.sleep(0.02)
    assert binary.name("401300") == "Cell::Grow"
    assert binary.name("401100") == "FUN_00401100"  # Its name was taken back.
    part = client.get("/api/live?project=demo").json["parts"][
        "@bin/" + EXPORT["program"]
    ]
    assert part["text"] == "Names are live"  # Names of unknown age are not news.
    node = f"@bin/{EXPORT['program']}/Cell:401300"
    found = client.get(
        "/api/box/source", query_string={"project": "demo", "node": node}
    ).json
    assert found == {"code": "int x;", "reason": None, "language": "c"}
    server.shutdown()
    assert set(asked) <= {
        "initialize",
        "notifications/initialized",
        "search_symbols_by_name",
        "decompile_function",
    }


def test_large_codebases_open_one_level_at_a_time():
    nodes = [
        {"id": f"@b/{g}/x.py:f{i}", "path": f"@b/{g}/x.py", "name": f"f{i}"}
        for g in "ab"
        for i in range(3)
    ]
    graph = {
        "nodes": nodes,
        "edges": [["@b/a/x.py:f0", "@b/b/x.py:f1"], ["@b/a/x.py:f0", "@b/a/x.py:f1"]],
        "links": [["app.py:run", "@b/a/x.py:f2", "uses"]],
    }
    top = layers.level(graph, "@b", True, most=4)
    assert [(b["id"], b["count"]) for b in top["boxes"]] == [
        ("@b/a", 3),
        ("@b/b", 3),
    ] and not top["nodes"]
    assert top["edges"] == [["@b/a", "@b/b", "calls", True]]
    assert top["links"] == [["app.py:run", "@b/a", "uses", True]]
    inside = layers.level(graph, "@b/a", True, most=4)
    assert len(inside["nodes"]) == 3
    assert ["@b/a/x.py:f0", "@b/b/x.py:f1", "calls", False] in inside["edges"]
    # A single folder on the way is skipped.
    one = {
        "nodes": nodes[:3] + [dict(nodes[0], id="@b/a/y.py:g", path="@b/a/y.py")],
        "edges": [],
    }
    assert layers.level(one, "@b", True, most=3)["wrap"][0]["id"] == "@b/a"


def test_voice_over_mcp(project):
    """Starts the real MCP process against a real server, with a window waiting for commands."""
    project(
        {
            "auth/login.py": "def check_token(): pass\n",
            "app.py": "def run(): check_token()\ndef other(): pass\n",
        }
    )
    server = make_server("127.0.0.1", 0, app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    process = subprocess.Popen(
        [sys.executable, "-m", "codeatlas.adapters.voice"],
        cwd=ROOT,
        env={**os.environ, "CODEATLAS_URL": url},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    count = 0

    def ask(method, **params):
        nonlocal count
        count += 1
        process.stdin.write(
            json.dumps(
                {"jsonrpc": "2.0", "id": count, "method": method, "params": params}
            )
            + "\n"
        )
        process.stdin.flush()
        answer = json.loads(process.stdout.readline())
        assert answer["id"] == count
        return answer["result"]

    def call(tool, **arguments):
        result = ask("tools/call", name=tool, arguments=arguments)
        return result["content"][0]["text"], result["isError"]

    try:
        assert ask("initialize", protocolVersion="2025-06-18")["capabilities"] == {
            "tools": {}
        }
        process.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
        from codeatlas.adapters import voice

        assert [t["name"] for t in ask("tools/list")["tools"]] == list(voice.TOOLS)

        voice.windows.clear()
        assert call("focus_node", node="run") == ("No CodeAtlas window is open", True)
        client = app.test_client()
        after = client.get("/api/voice/next?window=w&project=demo").json["after"]
        heard = []

        def listen():
            heard.extend(
                client.get(f"/api/voice/next?window=w&project=demo&after={after}").json[
                    "commands"
                ]
            )

        waiting = threading.Thread(target=listen)
        waiting.start()
        time.sleep(0.1)
        text, _ = call("list_nodes", query="auth")
        assert (
            "auth/login.py:check_token" in text
            and "called by 1" in text
            and "other" not in text
        )
        text, failed = call("highlight_nodes", nodes=["auth"], also="callers")
        assert not failed and "run" in text
        waiting.join(3)
        assert heard[0]["action"] == "highlight" and heard[0]["ids"] == [
            "auth",
            "app.py:run",
        ]
        assert call("toggle_layer", layer="mini map") == ("Mini map off", False)
        assert store.settings()["layers"] == {"minimap": False}
        text, failed = call("focus_node", node="zebra")
        assert failed and "Nothing on the map" in text

        # A tour is checked as a whole, and lines inside a file find the function around them.
        after = client.get("/api/voice/next?window=w&project=demo").json["after"]
        steps = [
            {"node": "run", "highlight": ["check_token"], "caption": "It starts here"},
            {"node": "auth/login.py", "lines": "1", "caption": "The check"},
        ]
        assert call("play_tour", title="Login", steps=steps) == (
            "Playing 'Login' with 2 steps",
            False,
        )
        (tour,) = client.get(
            f"/api/voice/next?window=w&project=demo&after={after}"
        ).json["commands"]
        assert tour["action"] == "tour" and tour["steps"] == [
            {
                "node": "app.py:run",
                "highlight": ["auth/login.py:check_token"],
                "lines": None,
                "caption": "It starts here",
            },
            {
                "node": "auth/login.py:check_token",
                "highlight": [],
                "lines": [1, 1],
                "caption": "The check",
            },
        ]
        text, failed = call(
            "play_tour", title="x", steps=[steps[0], steps[1] | {"lines": "7-9"}]
        )
        assert failed and "Step 2" in text

        # An agent can add what it knows, under its own name.
        text, _ = call("list_unknown", kind="function")
        assert "app.py:run | never explained" in text
        text, failed = call(
            "add_note", node="run", text="The first step", agent="Claude"
        )
        assert not failed and "app.py:run" in text
        assert "waiting for the worker" in call("list_unknown", query="run")[0]
        (note,) = client.get("/api/context?project=demo&node=app.py:run").json
        assert (note["author"], note["body"]) == ("Claude", "The first step")
        assert call("add_note", node="run", text="x", agent="")[1]
        assert not call("requeue", nodes=["run", "other"], agent="Claude")[1]
        with store.database() as db:
            assert db.execute("select count(*) from queue").fetchone() == (2,)
    finally:
        process.stdin.close()
        process.wait(5)
        server.shutdown()
