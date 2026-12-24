"""Retake every picture in the gallery from sample projects. Needs Playwright, Pillow and its Chromium.

.venv/bin/python docs/gallery/make.py            the diagram
.venv/bin/python docs/gallery/make.py charts     the Grafana page, on a throwaway Grafana
.venv/bin/python docs/gallery/make.py details    the remaining diagram views and animation
.venv/bin/python docs/gallery/make.py tour       the tour animation only
"""

import io
import itertools
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = Path(tempfile.mkdtemp(prefix="atlas-gallery-"))
os.environ["CODEATLAS_HOME"] = str(WORK / "home")
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from codeatlas import insight, layers, store, web
from codeatlas.adapters import projects as projects_adapter

PACKAGES = ("flask", "werkzeug", "jinja2", "click", "waitress", "markupsafe", "pip")
SAMPLE = WORK / "sample"
CODE = SAMPLE / "codeatlas"
IGNORE = shutil.ignore_patterns("static", "__pycache__", "node_modules")
CHROME = sorted(
    Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome")
)


def git(*args, root=None):
    who = ["-c", "user.name=Sample", "-c", "user.email=sample@example.invalid"]
    subprocess.run(
        ["git", "-C", root or SAMPLE, *who, *args], check=True, capture_output=True
    )


def edit(hours, agent, *changes):
    """Change the sample as if an agent had done it this many hours ago, then scan it."""
    then = time.time() - hours * 3600
    with store.database() as db:
        for name, old, new in changes:
            text = (CODE / name).read_text()
            if old not in text:
                raise ValueError(f"{name} no longer contains {old!r}")
            (CODE / name).write_text(text.replace(old, new, 1))
            if agent:
                db.execute(
                    "insert or replace into touches values(?,?,?,?,?,?,0)",
                    (
                        f"{hours}{name}",
                        "Sample",
                        f"codeatlas/{name}",
                        then - 1,
                        agent,
                        "Tidy up scan() and its alerts",
                    ),
                )
    clock, time.time = time.time, lambda: then
    try:
        store.scan("Sample", SAMPLE)
    finally:
        time.time = clock


def history():
    git("init")
    git("add", ".")
    git("commit", "-m", "Start")
    edit(31, None)
    for i in range(9):
        edit(
            29 - i / 4, "Codex", ("store.py", f"timeout={30 + i}", f"timeout={31 + i}")
        )
    edit(
        26,
        "Claude",
        (
            "roles.py",
            "CROWDED = 30",
            "CROWDED = 30\n\n\ndef crowded(ids):\n    return len(ids) >= CROWDED",
        ),
    )
    edit(
        25,
        "Codex",
        (
            "telemetry.py",
            "    missed = 0\n",
            "    missed = 0  # Spans without a match\n",
        ),
    )
    edit(
        9,
        "Claude",
        (
            "agents.py",
            "def seconds(",
            "def shorten(name):\n    return label(name)[:3]\n\n\ndef seconds(",
        ),
        (
            "monitor.py",
            "    hist = history(name)\n",
            "    hist = history(name)  # Newest first\n",
        ),
    )
    edit(
        8,
        "Antigravity",
        (
            "structure.py",
            "def digest(value):\n",
            "def digest(value):\n    value = str(value)\n",
        ),
    )
    git("commit", "-am", "Shorter names")
    edit(
        6,
        "Codex",
        (
            "telemetry.py",
            "def growth(rows):",
            "def spread(rows):\n    return summarize(rows)\n\n\ndef growth(rows):",
        ),
    )
    edit(
        3,
        "Claude",
        (
            "analyze.py",
            "def ask(",
            "def trimmed(text):\n    return text.strip()\n\n\ndef ask(",
        ),
        (
            "analyze.py",
            'note = json.loads(json.load(response)["response"])',
            'note = json.loads(trimmed(json.load(response)["response"]))',
        ),
    )
    edit(
        1.1,
        "Claude",
        ("agents.py", "def shorten(name):\n    return label(name)[:3]\n\n\n", ""),
        (
            "web.py",
            '    allowed = settings()["notify"]\n',
            '    for _ in range(1):\n        allowed = settings()["notify"]\n',
        ),
    )


def traffic():
    """Calls from the last five minutes, from fast and busy to slow and rare."""
    sid, rows, n = store.history("Sample")[0][0], [], 0
    now = time.time()
    for a, b, count, ms in [
        ("web.py:graph", "web.py:selected", 300, 3),
        ("web.py:graph", "agents.py:last_touch", 300, 4),
        ("web.py:live", "telemetry.py:metrics", 40, 28),
        ("web.py:graph", "roles.py:split", 6, 70),
        ("monitor.py:watch", "store.py:scan", 60, 240),
        ("store.py:scan", "store.py:load", 90, 15),
        ("store.py:scan", "structure.py:connect", 60, 33),
        # The parser finds no such call. Only the trace shows it.
        ("telemetry.py:ingest", "roles.py:classify", 20, 6),
    ]:
        for i in range(count):
            n += 1
            at = now - 1 - 280 * ((i * 0.618 + n % 7 / 9) % 1)
            rows.append(
                (
                    "Sample",
                    at,
                    sid,
                    f"t{n}",
                    "a",
                    "",
                    "codeatlas/" + a,
                    ms * 1.4 + i % 5,
                    i % 9 / 4,
                    int(b.endswith("scan") and i % 20 == 0),
                    None,
                )
            )
            rows.append(
                (
                    "Sample",
                    at,
                    sid,
                    f"t{n}",
                    "b",
                    "a",
                    "codeatlas/" + b,
                    ms + i % 3,
                    None,
                    0,
                    None,
                )
            )
    with store.database() as db:
        db.executemany("insert into spans values(?,?,?,?,?,?,?,?,?,?,?)", rows)


def words():
    now = time.time()
    snap = store.load("Sample")
    nodes = {n["id"].split("/")[-1]: n for n in snap["nodes"]}
    stamps = insight.note_versions("Sample", snap)
    notes = {
        "store.py:scan": "Reads the inventory, calls parse for each file and compares the result with load. Opens problems with alert() and closes them in settle_nodes.",
        "store.py:load": "Fetches one stored snapshot through database and unpacks it.",
        "telemetry.py:metrics": "Groups recent spans by function and by call, then hands each group to summarize.",
        "roles.py:classify": "Picks a shape and an icon from the names a function uses.",
    }
    with store.database() as db:
        for key, text in notes.items():
            n = nodes[key]
            body = {
                "explanation": text,
                "technique": "Incremental comparison",
                "complexity": "O(n)",
                "confidence": "high",
            }
            db.execute(
                "insert or replace into notes values(?,?,?,?,?)",
                (
                    "Sample",
                    "node:" + n["id"],
                    stamps[n["id"]],
                    "qwen2.5-coder:7b",
                    json.dumps(body),
                ),
            )
        remark = "Keep attribution() before snapshot():\n```python\nauthor = attribution(db, project, since, now)\n```"
        db.execute(
            "insert into remarks(project,node,agent,ts,body) values('Sample','codeatlas/store.py:scan','Claude',?,?)",
            (now - 9000, remark),
        )
        store.alert(
            db,
            "Sample",
            "Latency regression",
            "p95 increased after this revision, most of all in scan()",
            node="codeatlas/store.py:scan",
            agent="Codex",
        )
        store.alert(
            db,
            "Pallets",
            "New cycle",
            "Now calls back into itself through other functions",
            node="jinja2/compiler.py",
        )
        for agent, module, tokens in [
            ("Codex", "codeatlas/store.py", 182000),
            ("Claude", "codeatlas/web.py", 96000),
        ]:
            db.execute(
                "insert into usage values(?,?,?,?,?,?,?)",
                (now, "Sample", agent, module, tokens, "s", 64000),
            )
        for name in store.projects():
            db.execute(
                "insert or replace into health values(?,?,null)", (name, now + 3600)
            )
    files = {}
    for n in snap["nodes"]:
        lines = files.setdefault(n["path"], {"executed_lines": []})["executed_lines"]
        if not n["path"].endswith(("monitor.py", "analyze.py", "__main__.py")):
            lines.append(n["line"] + 1)
    (store.HOME / f"coverage-{snap['id']}.json").write_text(
        json.dumps({"files": files})
    )


COVE = {
    "project.godot": '[application]\nrun/main_scene="res://game/scenes/harbor.tscn"\n',
    "game/scenes/harbor.tscn": '[gd_scene format=3]\n[ext_resource path="res://game/harbor.gd"]\n'
    '[ext_resource path="res://game/art/boat.png"]\n[ext_resource path="res://game/art/water.gdshader"]\n',
    "game/scenes/dive.tscn": '[gd_scene format=3]\n[ext_resource path="res://game/diver.gd"]\n'
    '[ext_resource path="res://game/art/reef.glb"]\n',
    "game/harbor.gd": 'extends Node\n\nfunc _ready():\n\tload_boat()\n\tplay(preload("res://game/sound/waves.wav"))\n\n'
    'func load_boat():\n\tvar t = load("res://game/art/boat.png")\n\tstart_dive()\n\n'
    'func start_dive():\n\tget_tree().change_scene_to_file("res://game/scenes/dive.tscn")\n',
    "game/diver.gd": "extends Node\n\n# ghidra 0x00401200 - drag grows with the square of the speed\nfunc swim(speed):\n\treturn drag(speed)\n\n"
    'func drag(speed):\n\t# ghidra 0x00401300\n\treturn speed * speed\n\nfunc bubble():\n\tplay(preload("res://game/sound/bubble.wav"))\n\tswim(1)\n',
    "server/tides.py": "def update():\n    return 1\n",
    "server/main.py": "import psycopg2\nimport requests\nfrom flask import Flask, jsonify, request\n\napp = Flask(__name__)\n\n\n"
    "def scores():\n    return jsonify(read_scores(request.args))\n\n\ndef read_scores(q):\n    db = psycopg2.connect('postgres://db/cove')\n"
    "    return db\n\n\ndef buy():\n    requests.post('https://api.stripe.com/v1/charges')\n    return jsonify(mail())\n\n\n"
    "def mail():\n    requests.post('http://mailer:9000/send')\n\n\ndef start():\n    app.run(port=8000)\n",
    "mailer/send.py": "import json\nimport redis\n\n\ndef work():\n    settings = json.load(open('mailer/settings.json'))\n    deliver(settings)\n\n\n"
    "def deliver(settings):\n    redis.Redis().incr('sent')\n",
    "mailer/settings.json": '{\n  "from": "harbor@example.com",\n  "retries": 3,\n  "api_key": "not-a-real-key",\n  "topics": ["scores", "tides"]\n}\n',
    "compose.yaml": "services:\n  api:\n    build: ./server\n    depends_on: [db]\n    environment: {MAIL_URL: 'http://mailer:9000'}\n"
    "  mailer:\n    build: ./mailer\n    depends_on: [queue]\n  db: {image: 'postgres:16'}\n  queue: {image: 'redis:7'}\n",
}


def silent_audio(path, seconds):
    """A silent fixture that fills the sample audio node and preview."""
    rate = 11025
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", ""))
        out.writeframes(bytes(round(seconds * rate) * 2))


def reef(path):
    """A small coral reef as a GLB file: a flat rock with cones on it."""
    parts = [((0, -0.12, 0), 1.5, 0.12, 9, (0.35, 0.33, 0.42))]
    colors = [(0.95, 0.45, 0.4), (0.98, 0.72, 0.3), (0.55, 0.4, 0.85), (0.3, 0.75, 0.7)]
    for i in range(15):
        turn, away = i * 2.4, 0.22 + 0.075 * i
        at = (math.cos(turn) * away, 0, math.sin(turn) * away)
        parts.append((at, 0.2 - i * 0.005, 0.95 - 0.045 * i, 7, colors[i % 4]))
    data, views, accessors, meshes, materials = b"", [], [], [], []
    for (x, y, z), wide, high, sides, color in parts:
        rows = []
        for i in range(sides):
            a, b = math.tau * i / sides, math.tau * (i + 1) / sides
            foot = [(x + math.cos(k) * wide, y, z + math.sin(k) * wide) for k in (a, b)]
            slope = math.hypot(wide, high)
            for point, turn in (
                (foot[0], a),
                ((x, y + high, z), (a + b) / 2),
                (foot[1], b),
            ):
                normal = (
                    math.cos(turn) * high / slope,
                    wide / slope,
                    math.sin(turn) * high / slope,
                )
                rows.append((point, normal))
        for k in (0, 1):
            raw = b"".join(struct.pack("<3f", *row[k]) for row in rows)
            views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(raw)})
            accessor = {
                "bufferView": len(views) - 1,
                "componentType": 5126,
                "count": len(rows),
                "type": "VEC3",
            }
            if not k:
                accessor["min"] = [min(r[0][i] for r in rows) for i in range(3)]
                accessor["max"] = [max(r[0][i] for r in rows) for i in range(3)]
            accessors.append(accessor)
            data += raw
        materials.append(
            {
                "doubleSided": True,
                "pbrMetallicRoughness": {
                    "baseColorFactor": [*color, 1],
                    "metallicFactor": 0,
                    "roughnessFactor": 0.7,
                },
            }
        )
        at = len(accessors) - 2
        meshes.append(
            {
                "attributes": {"POSITION": at, "NORMAL": at + 1},
                "material": len(materials) - 1,
            }
        )
    scene = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": meshes}],
        "materials": materials,
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(data)}],
    }
    text = json.dumps(scene).encode()
    text += b" " * (-len(text) % 4)
    size = 12 + 8 + len(text) + 8 + len(data)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, size)
        + struct.pack("<I4s", len(text), b"JSON")
        + text
        + struct.pack("<I4s", len(data), b"BIN\0")
        + data
    )


WEB = {
    "shop/app.py": "import json\nimport logging\n\nfrom flask import Flask, jsonify, request\n\nfrom shop.cart import add, total\n"
    "from shop.pages import page\n\napp = Flask(__name__)\nlog = logging.getLogger(__name__)\n\n\n"
    "def home():\n    return page('home', items=add([], 'tea'))\n\n\ndef buy():\n    order = json.loads(request.data)\n"
    "    log.info('order')\n    return jsonify(total(order))\n\n\ndef start():\n    app.run(port=8100)\n",
    "shop/cart.py": "def add(items, name):\n    return [*items, name]\n\n\ndef price(item):\n    return len(item)\n\n\n"
    "def total(items):\n    return sum(price(i) for i in items)\n",
    "shop/pages.py": "import os\n\nfrom jinja2 import Environment, select_autoescape\nfrom markupsafe import escape\n\n\n"
    "def environment():\n    return Environment(autoescape=select_autoescape())\n\n\ndef page(name, **values):\n"
    "    return environment().from_string(escape(name)).render(**values)\n",
    "shop/compat.py": "try:\n    from StringIO import StringIO\n    import distutils\n    import imp\nexcept ImportError:\n"
    "    from io import StringIO\n\n\ndef buffer():\n    return StringIO()\n",
    "serve.py": "import click\nfrom waitress import serve\n\nfrom shop.app import app\n\n\n@click.command()\ndef main():\n"
    "    serve(app, port=8100)\n",
}


def web_stack():
    """A small shop. Its packages are in a virtual environment inside the project, as most are."""
    root = WORK / "web"
    for path, text in WEB.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    import flask

    site = Path(flask.__file__).parents[1]
    home = root / "env/lib/python3.12/site-packages"
    for name in PACKAGES:
        shutil.copytree(site / name, home / name, ignore=IGNORE)
    (root / "env/pyvenv.cfg").write_text("version = 3.12.3\n")
    return root


def running(projects):
    """A made-up computer, so no picture shows what really runs on this one."""
    now, processes, listeners = time.time(), {}, []

    def start(pid, args, port=None, parent=1, hours=70.0, cwd="/", unit="", uid=1000):
        args = [str(a) for a in args]
        processes[pid] = SimpleNamespace(
            pid=pid, parent=parent, name=args[0].rsplit("/", 1)[-1], args=args, uid=uid,
            unit=unit, cwd=str(cwd), since=now - hours * 3600,
        )  # fmt: skip
        if port:
            listeners.append(SimpleNamespace(port=port, udp=False, uid=uid, pid=pid))

    def unit(name, main=0, args=(), when=(), starts=(), about="", state="active"):
        return SimpleNamespace(
            id=name, scope="system", about=about, args=[str(a) for a in args], main=main, state=state,
            boot=True, cwd="/", listen=[], starts=list(starts), when=list(when),
        )  # fmt: skip

    sample, cove = projects["Sample"], projects["Star Cove"]
    start(100, ["/usr/sbin/sshd", "-D"], 22, unit="ssh.service", uid=0)
    start(110, ["/usr/lib/postgresql/16/bin/postgres"], 5432, unit="postgresql.service")
    start(120, ["/usr/sbin/cupsd", "-l"], 631, unit="cups.service")
    start(130, ["/usr/bin/ollama", "serve"], 11434, unit="ollama.service")
    start(140, ["/opt/tidewatch/bin/tidewatch", "--token=x"], 7788, hours=340)
    start(150, ["/usr/bin/python3", "/opt/tools/sync.py"], 9230, hours=5)
    start(
        200,
        ["/usr/bin/python3", "-m", "codeatlas.web"],
        8741,
        cwd=sample,
        unit="atlas-web.service",
    )
    start(210, ["/usr/bin/prometheus"], 9096, unit="prometheus.service", hours=90)
    start(220, ["/usr/bin/grafana", "server"], 3000, unit="grafana.service", hours=90)
    start(300, ["/usr/bin/python3", "server/main.py"], 8000, cwd=cove, hours=4)
    start(310, ["/usr/bin/python3", "mailer/send.py"], cwd=cove, parent=300, hours=4)
    start(320, ["/opt/cache/bin/shellcache", "--size", "64"], parent=310, hours=3)
    units = [
        unit("ssh.service", 100, ["/usr/sbin/sshd", "-D"]),
        unit("postgresql.service", 110, ["/usr/lib/postgresql/16/bin/postgres"]),
        unit("cups.service", 120, ["/usr/sbin/cupsd"]),
        unit("ollama.service", 130, ["/usr/bin/ollama", "serve"]),
        unit("atlas-web.service", 200, ["/usr/bin/python3", "-m", "codeatlas.web"]),
        unit("prometheus.service", 210, ["/usr/bin/prometheus"]),
        unit("grafana.service", 220, ["/usr/bin/grafana", "server"]),
        unit(
            "tides.service",
            0,
            ["/usr/bin/python3", cove / "server/tides.py"],
            state="inactive",
        ),
        unit("tides.timer", when=["Calendar=*-*-* 04:30:00"], starts=["tides.service"]),
        unit(
            "fstrim.timer",
            when=["Calendar=Mon *-*-* 00:00:00"],
            starts=["fstrim.service"],
        ),
        unit("bluetooth.service", 0, ["/usr/libexec/bluetoothd"], about="Bluetooth"),
    ]
    look = SimpleNamespace(
        processes=processes,
        listeners=listeners,
        links={(300, "", 7788), (300, "", 5432), (300, "203.0.113.24", 443)},
        sockets={},
        units={u.id: u for u in units},
        jobs=[],
        containers={},
        booted=now - 400 * 3600,
        ephemeral=32768,
    )
    layers.installed()["services"].machine = SimpleNamespace(look=lambda: look)


FAMILIES = {
    "Diver": "Swim Drag Breathe Surface Turn Sink Grab Wave",
    "Reef": "Grow Spawn Sway Color Break",
    "Boat": "Steer Rock Dock Load Honk",
    "Water": "Step Foam Tide Reflect",
    "Sound": "Play Mix Fade",
}


def cove():
    """A small made-up game with a server, so every add-on has something to draw."""
    root = WORK / "cove"
    for path, text in COVE.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    for folder in ("game/art", "game/sound"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / "game/art/water.gdshader").write_text(
        "shader_type canvas_item;\n\nuniform float speed = 0.6;\n\nvoid fragment() {\n"
        "\tUV.x += sin(TIME * speed + UV.y * 12.0) * 0.02;\n}\n"
    )
    reef(root / "game/art/reef.glb")
    silent_audio(root / "game/sound/waves.wav", 4)
    silent_audio(root / "game/sound/bubble.wav", 0.6)
    boat = Image.new("RGBA", (320, 200), "#7cc6e8")
    draw = ImageDraw.Draw(boat)
    draw.rectangle((0, 135, 320, 200), fill="#2b6f9e")
    draw.polygon([(60, 120), (260, 120), (225, 160), (95, 160)], fill="#a3542c")
    draw.polygon([(160, 25), (160, 112), (232, 112)], fill="#fdf6e3")
    draw.polygon([(150, 45), (150, 112), (100, 112)], fill="#f2d398")
    boat.save(root / "game/art/boat.png")
    import flask

    site = root / ".venv/lib/python3.12/site-packages"
    shutil.copytree(Path(flask.__file__).parent, site / "flask", ignore=IGNORE)
    (root / "run.sh").write_text(f"start() {{\n  python {WORK / 'small'}/main.py\n}}\n")
    functions, calls = [], []
    for name in [f"{f}_{w}" for f, words in FAMILIES.items() for w in words.split()]:
        functions.append([f"{0x401000 + 0x100 * len(functions):08x}", name, 96, 0])
    # The two that the game cites.
    functions[2][1], functions[3][1] = "Diver_Swim2", "Diver_Drag2"
    for i in range(4000):
        functions.append(
            [f"{0x410000 + 0x40 * i:08x}", f"FUN_{0x410000 + 0x40 * i:08x}", 40, 0]
        )
    for i in range(1, 900):
        calls.append([functions[i * 7 % 60][0], functions[i][0]])
    folder = store.HOME / "ghidra"
    folder.mkdir()
    export = {
        "project": "Star Cove",
        "program": "cove_1998.exe",
        "language": "x86:LE:32:default",
        "path": "cove_1998.exe",
    }
    (folder / "cove.json").write_text(
        json.dumps(export | {"functions": functions, "calls": calls})
    )
    (folder / "cove.renames").write_text(
        "00401200\tDiver_ComputeSwimSpeed\n00401300\tDiver_ComputeDrag\n"
    )
    # The samples share package names by accident, which would link them.
    projects_adapter.packages = lambda name, root: set()
    docker = layers.installed()["docker"]
    states = {
        "api": ("running", "Up 3 days"),
        "mailer": ("running", "Up 2 minutes (health: starting)"),
        "db": ("running", "Up 3 days (healthy)"),
    }
    file = str(root / "compose.yaml")
    docker.containers = lambda: [[k, str(root), file, k, *v] for k, v in states.items()]
    return root


def sample():
    store.init()
    shutil.copytree(ROOT / "codeatlas", CODE, ignore=IGNORE)
    shutil.copytree(ROOT / "tests", SAMPLE / "tests", ignore=IGNORE)
    shutil.copytree(ROOT / "ui/src", SAMPLE / "ui", ignore=IGNORE)
    import flask

    site = Path(flask.__file__).parents[1]
    for name in PACKAGES:
        if name != "pip":
            shutil.copytree(site / name, WORK / "pallets" / name, ignore=IGNORE)
    small = WORK / "small"
    small.mkdir()
    (small / "main.py").write_text(
        "def add(a, b):\n    return a + b\n\n\ndef main():\n    print(add(1, 2))\n"
    )
    projects = {
        "Sample": SAMPLE,
        "Web stack": web_stack(),
        "Pallets": WORK / "pallets",
        "Calculator": small,
        "Star Cove": cove(),
    }
    (store.HOME / "projects.json").write_text(
        json.dumps({k: str(v) for k, v in projects.items()})
    )
    history()
    running(projects)
    for name in ("Web stack", "Pallets", "Calculator", "Star Cove"):
        git("init", root=projects[name])
        git("add", ".", root=projects[name])
        git("commit", "-m", "Start", root=projects[name])
        store.scan(name, projects[name])
    for name, root in projects.items():
        layers.survey(name, root)
    traffic()
    words()
    reset = time.time() + 3 * 86400
    web.weekly = lambda: {
        "Codex": {"percent": 62, "reset": reset},
        "Claude": {"percent": 38, "reset": reset},
    }


def serve():
    server = make_server("127.0.0.1", 0, web.app, threaded=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


class Camera:
    def __init__(self, browser, url):
        self.page = browser.new_page(viewport={"width": 1400, "height": 875})
        self.page.set_default_timeout(10000)
        self.page.on("pageerror", lambda e: print("Page error:", e))
        self.url = url

    def start(self, project="Sample", *path):
        self.page.goto(f"{self.url}?project={project}")
        self.page.locator(".node").first.wait_for(timeout=60000)
        self.rest()
        for name in path:
            self.node(name).click()
            self.rest(1200)

    def node(self, name):
        exact = self.page.locator(".name", has_text=re.compile(f"^{re.escape(name)}$"))
        return self.page.locator(".node", has=exact).first

    def rest(self, wait=600):
        self.page.mouse.move(-10, -10)
        self.page.wait_for_timeout(wait)

    def tool(self, label):
        self.page.get_by_role("button", name=re.compile("^" + label)).first.click()
        self.page.wait_for_timeout(500)

    def find(self, text):
        self.page.keyboard.press("/")
        self.page.keyboard.type(text)
        self.page.keyboard.press("Enter")
        self.rest(1500)

    def shot(self, name, width=1400):
        image = Image.open(io.BytesIO(self.page.screenshot())).convert("RGB")
        if width != image.width:
            image = image.resize(
                (width, round(image.height * width / image.width)), Image.LANCZOS
            )
        image.save(HERE / f"{name}.webp", quality=84, method=6)
        print(name)

    def over(self, selector, part=0.45):
        """Point at the middle of an arrow."""
        at = self.page.locator(selector).first.evaluate(
            "(e,t)=>{const p=e.getPointAtLength(e.getTotalLength()*t).matrixTransform(e.getScreenCTM());return [p.x,p.y]}",
            part,
        )
        self.page.mouse.move(*at)
        self.page.wait_for_timeout(800)


def pictures(cam):
    page = cam.page
    cam.start("Web stack")
    cam.shot("stack")
    cam.start("Pallets")
    cam.shot("big")
    crowded = "click/_compat.py"
    layouts = {
        "TB": "Top to bottom",
        "LR": "Left to right",
        "grouped": "Grouped by module",
        "condensed": "Condensed",
    }
    for key, label in layouts.items():
        cam.start("Pallets", "click", "_compat.py")
        cam.tool("Layout$")
        page.locator(".pop").get_by_label(label, exact=True).click()
        page.keyboard.press("Escape")
        cam.rest(1400)
        cam.shot("layout-" + key, 1000)
        if key == "condensed":
            cam.node("open_stream").hover()
            page.wait_for_timeout(900)
            cam.shot("packed")
            cam.rest()
    # The condensed layout from the last round keeps this one readable.
    cam.find(crowded)
    page.locator(".panel .next", has_text="split").click()
    cam.rest()
    cam.shot("split")

    cam.start("Sample", "codeatlas")
    cam.shot("hotspots")
    cam.over(".arrow.steady")
    cam.shot("arrow")
    cam.rest()
    cam.over(".arrow.seen")
    cam.shot("dotted")
    cam.rest()
    cam.node("store.py").hover()
    page.wait_for_timeout(800)
    cam.shot("box")
    cam.rest()
    cam.tool("Search")
    page.keyboard.type("sc")
    page.wait_for_timeout(300)
    cam.shot("search")
    page.keyboard.press("Escape")
    cam.tool("Switch project")
    cam.shot("projects")
    page.keyboard.press("Escape")

    cam.start("Sample", "codeatlas", "store.py")
    cam.shot("open")
    cam.node("scan").hover()
    page.wait_for_timeout(800)
    cam.shot("hover")
    cam.rest()
    cam.node("scan").click()
    cam.rest(1000)
    page.locator(".panel .note .ref", has_text="load").hover()
    cam.shot("panel")

    cam.start("Sample", "codeatlas")
    for label, name in [
        ("Alerts", "alerts"),
        ("Agents and limits", "agents"),
        ("Where time goes", "flame"),
    ]:
        cam.tool(label)
        cam.rest()
        cam.shot(name)
        page.keyboard.press("Escape")
    cam.tool("More")
    cam.tool("Desktop notifications")
    cam.rest()
    cam.shot("settings")
    page.keyboard.press("Escape")
    cam.tool("Live numbers")
    cam.rest()
    cam.shot("stats")
    cam.tool("Live numbers")
    details(cam)


def details(cam):
    page = cam.page
    cam.start("Sample", "codeatlas")
    cam.tool("Fit everything")
    mini = page.locator(".react-flow__minimap:not(.covered) rect")
    mini.first.hover()
    page.wait_for_timeout(900)
    cam.shot("minimap")
    cam.rest()

    cam.start("Sample", "codeatlas")
    page.locator(".track").focus()
    for _ in range(5):
        page.keyboard.press("ArrowLeft")
    page.wait_for_timeout(1500)
    page.evaluate("document.activeElement.blur()")
    cam.rest()
    cam.shot("time")
    page.locator(".moment b").click()
    cam.rest(900)
    cam.shot("step")

    cam.start("Sample", "codeatlas")
    cam.tool("Compare")
    cam.rest(1200)
    cam.shot("compare")
    cam.start("Sample")
    cam.tool("Guided tour")
    cam.rest(1600)
    cam.shot("tour")

    around(cam)
    explained(cam)
    insights(cam)

    for mode in [
        "Hot paths",
        "Changes",
        "Churn",
        "Test coverage",
        "Uncalled code",
        "Agents",
    ]:
        cam.start("Sample", "codeatlas")
        cam.tool("Color by")
        page.locator(".pop").get_by_label(mode, exact=True).click()
        page.keyboard.press("Escape")
        cam.rest()
        cam.shot(
            "color-" + mode.split()[-1].lower() if mode != "Hot paths" else "color-hot",
            1000,
        )
    store.configure(lambda s: s["layouts"].clear())


def around(cam):
    """What add-ons draw around the code, and the panel that switches it all."""
    page = cam.page
    cam.start("Star Cove")
    page.wait_for_timeout(10500)  # Status arrives with the next refresh.
    cam.shot("around")
    cam.start("Star Cove", "game")
    for name in ("scenes", "art", "sound"):
        cam.node(name).click()
        cam.rest(1100)
    cam.tool("Fit everything")
    cam.shot("assets")
    cam.node("reef.glb").hover()
    page.wait_for_timeout(2500)
    cam.shot("model")
    cam.rest()
    cam.start("Star Cove", "mailer")
    cam.node("settings.json").click()
    cam.rest(1000)
    cam.shot("config")
    cam.start("Star Cove", "Running from this project")
    cam.shot("running")
    cam.start("Star Cove")
    page.get_by_label("Send back with a note: tidewatch").click()
    page.wait_for_timeout(500)
    page.locator("textarea").fill(
        "Installed on 3 May by the tide station, which also sends the scores."
    )
    cam.rest()
    cam.shot("sendback")
    cam.start("Star Cove", "Libraries", "flask")
    cam.tool("Show the whole codebase")
    cam.rest(1800)
    cam.shot("library")
    cam.start("Star Cove", "cove_1998.exe")
    cam.tool("Show the whole codebase")
    cam.rest(1500)
    cam.node("Diver").click()
    cam.rest(1500)
    cam.shot("binary")

    cam.start("Sample", "codeatlas")
    page.keyboard.press("l")
    page.get_by_role("switch", name="Numbers on arrows").click()
    cam.rest(900)
    cam.shot("switches")
    page.keyboard.press("Escape")
    cam.rest(700)
    cam.shot("numbers")
    store.configure(lambda s: s["layers"].clear())
    cam.start("Sample")
    page.wait_for_timeout(500)
    say = {
        "tool": "highlight_nodes",
        "arguments": {"nodes": ["codeatlas/agents.py:attribution"], "also": "callers"},
    }
    answer = web.app.test_client().post("/api/voice/call", json=say).json
    if not answer["ok"]:
        raise ValueError(answer["text"])
    cam.rest(1800)
    cam.shot("voice")


def explained(cam):
    """A tour from an agent, words on arrows, and what the styles mean."""
    page = cam.page
    cam.start("Sample", "codeatlas", "agents.py")
    cam.node("attribution").click()
    cam.rest(1200)
    cam.shot("words")
    cam.start("Sample", "codeatlas")
    page.get_by_label("What does it look like?").click()
    cam.over(".arrow.steady")
    page.mouse.down()
    page.mouse.up()
    page.wait_for_timeout(600)
    cam.shot("dictionary")
    page.keyboard.press("Escape")
    cam.start("Sample")
    page.wait_for_timeout(500)
    scan = next(
        n for n in store.load("Sample")["nodes"] if n["id"] == "codeatlas/store.py:scan"
    )
    text = (CODE / "store.py").read_text().splitlines()
    first = next(
        i for i in range(scan["line"], scan["end"]) if "for path in files:" in text[i]
    )
    steps = [
        {
            "node": "codeatlas/monitor.py:watch",
            "highlight": ["codeatlas/store.py:scan"],
            "caption": "The watcher notices a saved file and calls scan.",
        },
        {
            "node": "codeatlas/store.py:scan",
            "highlight": ["codeatlas/structure.py:parse"],
            "lines": f"{first + 1}-{first + 10}",
            "caption": "Every file goes to parse, which lists its functions.",
        },
    ]
    say = {
        "tool": "play_tour",
        "arguments": {"title": "How a save becomes a snapshot", "steps": steps},
    }
    answer = web.app.test_client().post("/api/voice/call", json=say).json
    if not answer["ok"]:
        raise ValueError(answer["text"])
    page.wait_for_timeout(800)
    page.get_by_label("Step forward").click()
    cam.rest(1800)
    cam.shot("walkthrough")


def insights(cam):
    """Show the model views using saved sample answers, then show a feedback decision."""
    snap = store.load("Sample")
    versions = insight.versions(snap)
    names = (
        "Command line",
        "Project adapters",
        "System services",
        "Graph and snapshots",
        "Telemetry and notes",
        "Tests",
        "Dashboard controls",
        "Diagram details",
        "Diagram layout",
    )
    for ids, name in zip(insight.groups(versions, True), names):
        insight.save(
            "Sample", "block", insight.fingerprint([versions[i] for i in ids]), name
        )
    page = cam.page
    cam.start("Sample")
    page.keyboard.press("l")
    page.get_by_role("switch", name="Rough architecture").click()
    page.locator(".sketch-heading").wait_for()
    cam.rest()
    cam.shot("rough")
    page.get_by_role("button", name="Exact map").click()
    cam.start("Sample", "codeatlas", "store.py")
    page.keyboard.press("l")
    page.get_by_role("switch", name="Explainer on focus").click()
    page.keyboard.press("Escape")
    cam.node("scan").click()
    page.locator(".explainer p").wait_for()
    cam.rest()
    cam.shot("explainer")
    page.keyboard.press("Escape")
    cam.tool("Alerts$")
    page.locator(".panel .alert").filter(has_text="slower").first.get_by_text(
        "Disagree"
    ).click()
    page.get_by_text("Right, but doesn’t matter here").click()
    page.get_by_label("Optional note").fill("This run included a one-time import.")
    cam.shot("feedback")
    page.keyboard.press("Escape")
    store.configure(lambda s: s["layers"].clear())


def clip(cam):
    """The moving picture: open two boxes, follow a name, then go back through the hours."""
    page = cam.page
    page.set_viewport_size({"width": 1120, "height": 700})
    cam.start("Sample")
    page.evaluate(
        """() => { const c = document.createElement('div');
        c.style.cssText = 'position:fixed;z-index:99;left:-30px;top:0;width:18px;height:18px;margin:-9px;border-radius:50%;background:#ffffffb0;box-shadow:0 0 0 2px #0008;pointer-events:none';
        document.body.append(c);
        addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true);
        addEventListener('mousedown', () => c.animate([{scale: 1}, {scale: .55}, {scale: 1}], 260), true); }"""
    )
    frames, stamps = [], []
    at = [560, 640]

    def roll(seconds):
        end = time.time() + seconds
        while time.time() < end:
            stamps.append(time.time())
            frames.append(page.screenshot(type="jpeg", quality=92))

    def go(target, click=True):
        box = target.bounding_box()
        to = [box["x"] + min(box["width"] / 2, 60), box["y"] + box["height"] / 2]
        for i in range(1, 9):
            t = i / 8 * (2 - i / 8)
            page.mouse.move(at[0] + (to[0] - at[0]) * t, at[1] + (to[1] - at[1]) * t)
            roll(0.01)
        at[:] = to
        if click:
            page.mouse.down()
            page.mouse.up()

    roll(0.7)
    go(cam.node("codeatlas"))
    roll(1.5)
    go(cam.node("store.py"))
    roll(1.5)
    go(cam.node("scan"))
    roll(1.4)
    go(page.locator(".panel .note .ref", has_text="parse"))
    roll(2.0)
    go(page.locator(".panel .close"))
    roll(0.4)
    go(page.get_by_label("Back to the top level"))
    roll(0.9)
    go(cam.node("codeatlas"))
    roll(1.3)
    slots = page.locator(".slot")
    for back in (2, 4, 5):
        go(slots.nth(slots.count() - back))
        roll(1.3)
    go(page.get_by_label("Back to now").last)
    roll(1.0)
    images = [
        Image.open(io.BytesIO(f)).resize((896, 560), Image.LANCZOS) for f in frames
    ]
    times = [max(20, round(1000 * (b - a))) for a, b in itertools.pairwise(stamps)] + [
        900
    ]
    images[0].save(
        HERE / "clip.webp",
        save_all=True,
        append_images=images[1:],
        duration=times,
        loop=0,
        quality=62,
        method=4,
    )
    print("clip", len(images), "frames")


def tour(cam):
    """The tour that plays itself: an example of use, with its captions, on Code Atlas's own code."""
    page = cam.page
    page.set_viewport_size({"width": 1120, "height": 700})
    cam.start("Sample")
    calls = web.app.test_client()
    calls.post("/api/voice/call", json={"tool": "toggle_layer", "arguments": {"layer": "speech", "on": False}})
    calls.post("/api/voice/call", json={"tool": "toggle_layer", "arguments": {"layer": "captions", "on": True}})
    steps = [
        {"node": "codeatlas/store.py:scan", "caption": "Saves a snapshot when code changes."},
        {"node": "codeatlas/structure.py:parse", "caption": "Finds functions and calls."},
        {"node": "codeatlas/agents.py:attribution", "caption": "Finds which agent made each change."},
        {"node": "ui/src", "caption": "Draws it all on this map."},
    ]
    answer = calls.post(
        "/api/voice/call",
        json={"tool": "play_tour", "arguments": {"title": "How Code Atlas works", "steps": steps}},
    ).json
    if not answer["ok"]:
        raise ValueError(answer["text"])
    frames, stamps, last = [], [], None
    while True:
        stamps.append(time.time())
        frames.append(page.screenshot(type="jpeg", quality=92))
        if last is None and page.get_by_text(f"{len(steps)} of {len(steps)}").count():
            last = time.time()
        if (last and time.time() - last > 3) or time.time() - stamps[0] > 40:
            break
    images = [
        Image.open(io.BytesIO(f)).resize((896, 560), Image.LANCZOS) for f in frames
    ]
    times = [max(20, round(1000 * (b - a))) for a, b in itertools.pairwise(stamps)] + [
        900
    ]
    images[0].save(
        HERE / "quick-tour.webp",
        save_all=True,
        append_images=images[1:],
        duration=times,
        loop=0,
        quality=60,
        method=4,
    )
    print("tour", len(images), "frames")


def charts(browser):
    """Fill a throwaway Prometheus with a sample day, and let a throwaway Grafana draw it."""
    runtime = ROOT / ".runtime"
    now = int(time.time())
    lines = {}

    def put(name, value, at, **tags):
        text = ",".join(f'{k}="{v}"' for k, v in tags.items())
        lines.setdefault("codeatlas_" + name, []).append(
            f"codeatlas_{name}{{{text}}} {value} {at}"
        )

    names = {"Sample": 41, "Pallets": 96, "Calculator": 4}
    # Runs a little into the future, so the rules see fresh numbers while the picture is taken.
    for at in range(now - 7 * 86400, now + 1200, 60):
        day = max(0, (at - now + 7 * 86400) / (7 * 86400))
        hours = (at - now) / 3600
        busy = max(0, 1 - abs(hours % 12 - 6) / 5)
        put("watch_age_seconds", 12, at)
        put("weekly_percent", round(40 + 22 * day), at, vendor="Codex")
        put("weekly_percent", round(20 + 18 * day), at, vendor="Claude")
        for agent, most in {"Codex": 34, "Claude": 27, "Antigravity": 9}.items():
            put(
                "agent_edits",
                int(most * min(1, day * 1.2)),
                at,
                project="Sample",
                agent=agent,
            )
        for agent, most in {"Codex": 182000, "Claude": 96000}.items():
            put(
                "agent_tokens",
                int(most * min(1, day * 1.1)),
                at,
                project="Sample",
                agent=agent,
            )
        put("alert", 0, at, project="all", kind="baseline", node="", agent="")
        put(
            "alert",
            1,
            at,
            project="Sample",
            kind="Latency regression",
            node="codeatlas/store.py:scan",
            agent="Codex",
        )
        put(
            "alert",
            1,
            at,
            project="Pallets",
            kind="New cycle",
            node="jinja2/compiler.py",
            agent="",
        )
        put(
            "finding",
            1,
            at,
            project="Sample",
            kind="Latency regression",
            node="codeatlas/store.py:scan",
            title="scan() in Sample: slower",
        )
        put(
            "finding",
            1,
            at,
            project="Pallets",
            kind="New cycle",
            node="jinja2/compiler.py",
            title="jinja2/compiler.py in Pallets: New cycle",
        )
        for i, (name, count) in enumerate(names.items()):
            put("changed_functions", count, at, project=name)
            if i < 2:
                put(
                    "latency_p95_ms",
                    round(40 + 60 * i + 70 * busy, 1),
                    at,
                    project=name,
                )
                put(
                    "calls_per_second", round(0.4 + (3 - i) * busy, 2), at, project=name
                )
                put("error_ratio", round(0.004 + 0.02 * busy * i, 4), at, project=name)
    data = WORK / "metrics.txt"
    data.write_text(
        "".join(f"# TYPE {k} gauge\n" + "\n".join(v) + "\n" for k, v in lines.items())
        + "# EOF\n"
    )
    binaries = runtime / "extracted/usr/bin"
    subprocess.run(
        [
            binaries / "promtool",
            "tsdb",
            "create-blocks-from",
            "openmetrics",
            data,
            WORK / "tsdb",
        ],
        check=True,
        capture_output=True,
    )
    (WORK / "prometheus.yml").write_text("global:\n  scrape_interval: 1m\n")
    provisioning = WORK / "provisioning"
    shutil.copytree(ROOT / "desktop/provisioning", provisioning)
    for path in provisioning.rglob("*.yaml"):
        # Never let the sample alerts reach the real dashboard.
        path.write_text(
            path.read_text().replace(":9096", ":9196").replace(":8741", ":9")
        )
    env = os.environ | {
        "GF_PATHS_DATA": str(WORK / "grafana"),
        "GF_PATHS_LOGS": str(WORK / "logs"),
        "GF_PATHS_PLUGINS": str(ROOT / "desktop/plugins"),
        "GF_PATHS_PROVISIONING": str(provisioning),
        "ATLAS_DASHBOARDS": str(ROOT / "desktop/dashboards"),
        "GF_SERVER_HTTP_PORT": "3100",
    }
    log = (WORK / "charts.log").open("w")
    running = [
        subprocess.Popen(
            [
                binaries / "prometheus",
                f"--config.file={WORK / 'prometheus.yml'}",
                f"--storage.tsdb.path={WORK / 'tsdb'}",
                "--web.listen-address=127.0.0.1:9196",
            ],
            stdout=log,
            stderr=log,
        ),
        subprocess.Popen(
            [
                runtime / "grafana/bin/grafana",
                "server",
                f"--homepath={runtime / 'grafana'}",
                f"--config={ROOT / 'desktop/grafana.ini'}",
            ],
            env=env,
            stdout=log,
            stderr=log,
        ),
    ]
    try:
        page = browser.new_page(viewport={"width": 1400, "height": 1120})
        for _ in range(60):
            try:
                page.goto("http://localhost:3100/api/health")
                break
            except Exception:  # noqa: BLE001
                time.sleep(1)

        page.goto("http://localhost:3100/d/codeatlas-numbers/numbers?kiosk")
        page.get_by_text("scan() in Sample: slower", exact=True).wait_for(timeout=30000)
        Image.open(io.BytesIO(page.screenshot())).convert("RGB").save(
            HERE / "charts.webp", quality=84, method=6
        )
        print("charts")
    finally:
        for process in running:
            process.terminate()
            process.wait(20)


def main():
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(
                executable_path=str(CHROME[-1]), args=["--enable-unsafe-swiftshader"]
            )
            if "charts" in sys.argv:
                charts(browser)
            else:
                sample()
                camera = Camera(browser, serve())
                if "details" in sys.argv:
                    details(camera)
                elif "tour" in sys.argv:
                    tour(camera)
                else:
                    pictures(camera)
                if "tour" not in sys.argv:
                    clip(camera)
            browser.close()
    finally:
        shutil.rmtree(WORK, ignore_errors=True)


if __name__ == "__main__":
    main()
