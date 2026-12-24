"""System services, and the notes that send something unknown back to the worker."""

import json
import os
import socket
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
from conftest import computer

from codeatlas import analyze, context, layers, monitor, store
from codeatlas.adapters.services import mentions, private, when
from codeatlas.adapters.services.machine import Machine, address, command, cron_jobs
from codeatlas.web import app


def process(pid, *args, parent=1, cwd="/", unit="", age=3600, uid=1000):
    return SimpleNamespace(
        pid=pid,
        parent=parent,
        name=args[0].rsplit("/", 1)[-1],
        args=list(args),
        uid=uid,
        unit=unit,
        cwd=str(cwd),
        since=time.time() - age,
    )


def listens(port, pid=None, uid=1000, udp=False):
    return SimpleNamespace(port=port, pid=pid, uid=uid, udp=udp)


def unit(name, **parts):
    return SimpleNamespace(
        **{
            "id": name,
            "scope": "system",
            "about": "",
            "args": [],
            "main": 0,
            "state": "active",
            "boot": True,
            "cwd": "/",
            "listen": [],
            "starts": [],
            "when": [],
        }
        | parts
    )


def running(*processes, **parts):
    return computer(processes={p.pid: p for p in processes}, **parts)


@pytest.fixture
def world(tmp_path, monkeypatch, machine):
    """A project and a made-up computer. world(files, now) maps it, and world.look(now) moves time on."""
    monkeypatch.setattr(store, "HOME", tmp_path / "data")
    store.init()
    root = tmp_path / "demo"
    root.mkdir()
    (store.HOME / "projects.json").write_text(json.dumps({"demo": str(root)}))
    adapter = layers.installed()["services"]

    def drawn():
        layer = layers.drawn("demo")
        return {n["id"]: n for n in layer["nodes"]}, {
            (a, b): [what, *seen[1:]] for a, b, what, *seen in layer["edges"]
        }

    def build(files, now):
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
        machine.now = now(root) if callable(now) else now
        adapter.seen = (0, None)
        store.scan("demo", root)
        layers.survey("demo", root)
        return drawn()

    def look(now):
        machine.now = now
        adapter.seen = (0, None)
        layers.tick(store.projects())
        return drawn()

    build.look, build.root, build.adapter = look, root, adapter
    return build


def test_code_finds_its_services_by_port_and_client(world):
    nodes, edges = world(
        {
            "app.py": "import psycopg2\nimport urllib.request\n\ndef save():\n    psycopg2.connect('dbname=x')\n\n"
            "def ask():\n    urllib.request.urlopen('http://127.0.0.1:7788/now')\n\n"
            "def far():\n    connect(host='10.0.0.9', port=22)\n",
            "conf/app.toml": "[cache]\nhost = 'localhost'\nurl = 'localhost:6379'\n",
            "tests/test_app.py": "def test():\n    open('http://localhost:631')\n",
        },
        running(
            process(10, "/usr/lib/postgresql/16/bin/postgres"),
            process(11, "/opt/odd/oddity", "--token", "hunter2"),
            process(12, "/usr/bin/redis-server"),
            process(13, "/usr/sbin/cupsd"),
            process(14, "/usr/sbin/sshd"),
            listeners=[
                listens(5432, 10),
                listens(7788, 11),
                listens(6379, 12),
                listens(631, 13),
                listens(22, 14),
                listens(9999),
                listens(40000, 11),
            ],
        ),
    )
    assert edges["app.py:ask", "@service/oddity-7788"]
    assert edges["conf/app.toml", "@service/redis"] == ["connects to"]
    # The client alone is enough when only one such database runs here. Nothing else claims it.
    assert ("app.py", "@service/postgres") in edges and "@db/PostgreSQL" not in nodes
    assert nodes["@service/postgres"]["kind"] == "database"
    # Nobody has to know a program for it to show up, and its secrets stay out.
    odd = nodes["@service/oddity-7788"]
    assert (odd["name"], odd["unknown"]) == ("oddity :7788", True)
    assert ["Ports", "7788"] in odd["facts"] and "hunter2" not in json.dumps(odd)
    assert nodes["@service/port-9999"]["name"] == "Unknown program :9999"
    # A port on another computer, and one that only a test names, are not needed here.
    needed = {b for _, b in edges}
    assert "@service/sshd" not in needed and "@service/cupsd" not in needed
    assert nodes["@service/sshd"]["parent"] == "@machine/ports"
    assert nodes["@service/sshd"]["aside"]


def test_running_programs_timers_and_hidden_connections(world):
    def now(root):
        return running(
            process(
                20, "/usr/bin/python3", "-m", "shop.web", cwd=root, unit="shop.service"
            ),
            process(21, "/bin/sh", "-c", "helper", parent=20),
            process(22, "/opt/helper", parent=21),
            process(23, "/usr/bin/vim", "shop/web.py", cwd=root),
            process(30, "/opt/quiet"),
            listeners=[listens(8100, 20), listens(7001, 30)],
            links={(20, "", 7001), (22, "192.0.2.7", 443)},
            units={
                u.id: u
                for u in (
                    unit(
                        "shop.service",
                        main=20,
                        args=["/usr/bin/python3", "-m", "shop.web"],
                    ),
                    unit(
                        "clean.service",
                        args=["/usr/bin/python3", f"{root}/jobs/clean.py"],
                        state="inactive",
                        boot=False,
                    ),
                    unit(
                        "clean.timer",
                        starts=["clean.service"],
                        when=["Calendar=*-*-* 04:30:00"],
                    ),
                    unit("other.service", args=["/usr/bin/other"]),
                )
            },
            jobs=[
                SimpleNamespace(
                    when="@reboot",
                    args=["bash", f"{root}/jobs/warm.sh"],
                    source="Your crontab",
                )
            ],
        )

    nodes, edges = world(
        {
            "shop/web.py": "def start():\n    app.run(port=8100)\n",
            "jobs/clean.py": "def clean(): pass\n",
            "jobs/warm.sh": "warm() { :; }\n",
        },
        now,
    )
    # The helper hangs under the program that started it, past the shell in between.
    assert nodes["@service/shop"]["parent"] == "@run"
    assert nodes["@run/helper"]["parent"] == "@service/shop"
    # An editor with a file of the project open is not part of the project.
    assert not any("vim" in i for i in nodes)
    assert edges["@service/shop", "shop/web.py"] == ["runs"]
    assert edges["shop/web.py:start", "@service/shop"] == ["listens"]
    # Connections that no code shows, to this computer and to another one.
    assert edges["shop/web.py", "@service/quiet-7001"] == ["connects to", True]
    assert edges["shop/web.py", "@remote/192.0.2.7-443"] == ["connects to", True]
    # Timers and cron jobs, with what they start.
    assert edges["@timer/clean.timer", "@run/clean.service"] == ["starts"]
    assert edges["@run/clean.service", "jobs/clean.py"] == ["runs"]
    assert nodes["@timer/clean.timer"]["caption"] == "Every day at 04:30"
    cron = next(n for i, n in nodes.items() if i.startswith("@timer/warm.sh"))
    assert (cron["parent"], cron["caption"]) == ("@run", "At every start")
    assert nodes["@boot/other.service"]["parent"] == "@machine/boot"
    live = layers.status("demo")[1]
    assert live["@service/shop"] == {"tone": "ok", "text": "Up 1h, port 8100"}
    assert live["@run/clean.service"]["text"] == "Idle"


def test_a_new_connection_shows_up_by_itself(world):
    cook = process(41, "/opt/kitchen")

    def at(root, *links):
        shop = process(40, "/usr/bin/python3", "shop.py", cwd=root)
        return running(
            shop,
            cook,
            listeners=[listens(8200, 40), listens(7002, 41)],
            links=set(links),
        )

    _, edges = world({"shop.py": "def start(): pass\n"}, lambda root: at(root))
    assert ("shop.py", "@service/kitchen-7002") not in edges
    _, edges = world.look(at(world.root, (40, "", 7002)))
    assert edges["shop.py", "@service/kitchen-7002"] == ["connects to", True]
    # It stays after the connection closes, and after a restart of CodeAtlas.
    world.adapter.home = None
    _, edges = world.look(at(world.root))
    assert ("shop.py", "@service/kitchen-7002") in edges


def test_tools_from_the_environment_are_not_code(world):
    """A test runner in .venv belongs to the project, and its files never become a folder of it."""

    def now(root):
        tool = root / ".venv/lib/python3.12/site-packages/tool/__main__.py"
        tool.parent.mkdir(parents=True)
        tool.write_text("def go(): pass\n")
        return running(
            process(45, "/usr/bin/python3", str(tool), cwd=root),
            links={(45, "192.0.2.9", 443)},
        )

    nodes, edges = world({"app.py": "def go(): pass\n"}, now)
    assert "@run/__main__.py" in nodes
    assert not any(".venv" in i for i in [*nodes, *(e for pair in edges for e in pair)])


def test_an_alert_when_a_needed_service_goes_down(world, monkeypatch):
    here = [process(50, "/usr/bin/redis-server"), process(51, "/usr/sbin/cupsd")]
    up = running(*here, listeners=[listens(6379, 50), listens(631, 51)])
    world({"app.py": "def go():\n    connect('localhost:6379')\n"}, up)

    def open_alerts():
        with store.database() as db:
            return db.execute(
                "select kind,node from alerts where resolved is null"
            ).fetchall()

    world.look(running())
    assert open_alerts() == []  # It could be a restart.
    clock = time.time
    monkeypatch.setattr(time, "time", lambda: clock() + 60)
    nodes, _ = world.look(running())
    # Only the one the code uses, and a rescan does not close it.
    assert open_alerts() == [("Service down", "@service/redis")]
    assert layers.status("demo")[1]["@service/redis"] == {"tone": "bad", "text": "Down"}
    (world.root / "app.py").write_text("def go():\n    connect('localhost:6379', 1)\n")
    store.scan("demo", world.root)
    assert len(open_alerts()) == 1 and "@service/redis" in nodes
    world.look(up)
    assert open_alerts() == []


def test_rename(world):
    now = running(process(60, "/opt/odd"), listeners=[listens(7003, 60)])
    world({"app.py": "def go():\n    connect('localhost:7003')\n"}, now)
    client = app.test_client()
    body = {"project": "demo", "node": "@service/odd-7003", "name": "Tide station"}
    assert client.post("/api/services/rename", json=body).status_code == 204
    node = {n["id"]: n for n in layers.drawn("demo")["nodes"]}["@service/odd-7003"]
    assert (node["name"], node["unknown"]) == ("Tide station", False)
    assert ["Found as", "odd"] in node["facts"]
    client.post("/api/services/rename", json=body | {"name": ""})
    node = {n["id"]: n for n in layers.drawn("demo")["nodes"]}["@service/odd-7003"]
    assert node["name"] == "odd :7003"


def test_docker_and_the_computer_agree_on_one_node(world):
    now = computer(
        listeners=[listens(5433)], containers={5433: ("demo-db-1", "postgres:16")}
    )
    nodes, edges = world(
        {
            "compose.yaml": "services:\n  db:\n    image: postgres:16\n    ports: ['5433:5432']\n",
            "app.py": "def go():\n    connect('postgres://localhost:5433/x')\n",
        },
        now,
    )
    assert "@service/docker-demo-db-1" not in nodes
    assert ("app.py:go", "@docker/db") in edges


def test_small_readers():
    assert address("0100007F:1F90") == ("127.0.0.1", 8080)
    assert address("00000000000000000000000001000000:0016") == ("::1", 22)
    assert address("0000000000000000FFFF00000100007F:0050") == ("127.0.0.1", 80)
    text = "{ path=/bin/x ; argv[]=/bin/x -a 'b c' ; ignore_errors=no ; pid=1 }"
    assert command(text) == ["/bin/x", "-a", "b c"]
    jobs = list(
        cron_jobs(
            "# no\nPATH=/bin\n0 6 * * * root /bin/a -b\n@daily root /bin/c\n", "f", 1
        )
    )
    assert [(j.when, j.args) for j in jobs] == [
        ("0 6 * * *", ["/bin/a", "-b"]),
        ("@daily", ["/bin/c"]),
    ]
    assert when("0 6 * * *") == "Every day at 06:00"
    assert when("UnitActiveUSec=1min") == "Every 1min"
    assert (
        private(["x", "--password", "p", "--api-key=k", "http://u:p@h/"])
        == "x --password … --api-key=… http://…@h/"
    )
    found = mentions(
        "a.py", "A = ('127.0.0.1', 8080)\nB = ['::1', '127.0.0.1']\nPORT = 90\n"
    )
    assert [f[:3] for f in found] == [(1, "here", 8080), (3, "port", 90)]


@pytest.mark.skipif(not os.path.exists("/proc/net/tcp"), reason="Needs Linux")
def test_it_sees_a_real_program(world):
    """The one test that looks at this computer: a server that starts here, and a client connected to it."""
    (world.root / "serve.py").write_text(
        "import socket, sys\n\n\ndef serve():\n    s = socket.create_server(('127.0.0.1', 0))\n"
        "    print(s.getsockname()[1], flush=True)\n    held = s.accept()\n    sys.stdin.read()\n\n\nserve()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "serve.py"],
        cwd=world.root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        port = int(child.stdout.readline())
        with socket.create_connection(("127.0.0.1", port)):
            look = Machine().look()
            view = world.adapter.view(look, {"demo": world.root})
    finally:
        child.stdin.close()
        child.wait(5)
    assert view.owned[child.pid] == ("demo", "serve.py")
    assert view.seat[child.pid] == "@service/serve.py"
    assert (os.getpid(), "", port) in look.links
    assert not any(
        pid == child.pid for pid, _, _ in look.links
    )  # It was called, and called nobody.


# Notes for the worker


@pytest.fixture
def model(monkeypatch):
    """A stand-in for the local model that repeats what it was given."""
    asked = []

    def complete(project, prompt, wanted):
        asked.append(prompt)
        return {
            k: "high" if k == "confidence" else f"Answer {len(asked)}" for k in wanted
        }

    monkeypatch.setattr(analyze, "complete", complete)
    return asked


def explained(node):
    graph = app.test_client().get("/api/graph?project=demo").json
    found = {n["id"]: n for n in graph["nodes"] + graph["layers"]["nodes"]}
    return (found[node].get("note") or {}).get("explanation")


def test_send_back_and_undo(world, model):
    now = running(process(70, "/opt/odd"), listeners=[listens(7004, 70)])
    world(
        {
            "app.py": "def go():\n    connect('localhost:7004')\n\ndef twin():\n    connect('localhost:7004')\n"
        },
        now,
    )
    client, odd = app.test_client(), "@service/odd-7004"
    listed = {u["id"]: u for u in client.get("/api/unknown?project=demo").json}
    assert listed[odd]["why"] == "not recognized" and "app.py:go" in listed

    def send(node, note=""):
        return client.post(
            "/api/context", json={"project": "demo", "node": node, "note": note}
        )

    assert send(odd, "Made by the tide tool").status_code == 201
    live = client.get("/api/live?project=demo").json
    assert live["context"] == {odd: [1, True]}
    monitor.enrich(store.projects())
    assert explained(odd) == "Answer 1"
    assert "Made by the tide tool" in model[0] and "app.py:go" in model[0]
    assert client.get("/api/live?project=demo").json["notes"] != live["notes"]
    assert odd not in {u["id"] for u in client.get("/api/unknown?project=demo").json}

    # A second note adds to the first. Taking it back restores the answer from before it.
    second = context.send_back("demo", odd, "No, by the moon tool", "Claude")
    monitor.enrich(store.projects())
    assert explained(odd) == "Answer 2" and "tide" in model[1] and "moon" in model[1]
    assert client.post(f"/api/context/{second}/undo").status_code == 204
    assert explained(odd) == "Answer 1"
    past = client.get(f"/api/context?project=demo&node={odd}").json
    assert [(p["author"], p["state"], bool(p["undone"])) for p in past] == [
        ("Claude", "done", True),
        ("", "done", False),
    ]
    assert client.post(f"/api/context/{second}/undo").status_code == 404

    # A note on one function does not change its twin, which has the same structure.
    send("app.py:go", "Runs at noon")
    monitor.enrich(store.projects())
    assert explained("app.py:go") == "Answer 3" and explained("app.py:twin") is None
    assert send("app.py:nope").status_code == 400
    assert "secret" in send(odd, "password = 'hunter2hunter2'").json["error"]


def test_a_taken_back_note_never_answers(world, monkeypatch, model):
    now = running(process(71, "/opt/odd"), listeners=[listens(7005, 71)])
    world({"app.py": "def go():\n    connect('localhost:7005')\n"}, now)
    row = context.send_back("demo", "@service/odd-7005", "Wrong")
    answer = analyze.complete

    def slow(*args):
        context.undo(row)  # While the model is thinking
        return answer(*args)

    monkeypatch.setattr(analyze, "complete", slow)
    monitor.enrich(store.projects())
    assert explained("@service/odd-7005") is None


def test_the_model_is_held_to_the_shape_of_an_answer(world, monkeypatch):
    """Without a schema, a small model renamed the keys and every explanation was lost."""
    world({"app.py": "def go(): pass\n"}, computer())
    sent = []

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self, *_):
            shown = {
                "explanation": "Goes",
                "technique": "x",
                "complexity": "O(1)",
                "confidence": "high",
            }
            return json.dumps({"response": json.dumps(shown)}).encode()

    def urlopen(request, timeout):
        sent.append(json.loads(request.data))
        return Answer()

    monkeypatch.setattr(analyze.urllib.request, "urlopen", urlopen)
    (node,) = store.load("demo")["nodes"]
    analyze.ask("demo", world.root, node)
    assert sent[0]["format"]["required"] == [
        "explanation",
        "technique",
        "complexity",
        "confidence",
    ]
    assert explained("app.py:go") == "Goes"
