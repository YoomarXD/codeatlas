"""Draws the system services a project depends on, by watching this computer instead of a list of names.

Whatever listens on a port is a node, also when nobody knows what it is. The code that names its port,
address, socket or unit gets an arrow to it, and so does a process of the project that connects to it.
What a project starts by itself is drawn as a tree. Services that are remembered but gone are down.
"""

import json
import posixpath
import re
import threading
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace

from flask import Blueprint, abort, request

from ... import layers, store
from ...layers import Adapter, ago
from ...structure import SECRET, digest
from .machine import PROC, Machine

# Programs worth calling by a plain name. Everything else shows up too, under its own name and port.
KNOWN = [
    (re.compile(rf"(?i)^(?:{test})\b"), name, kind)
    for test, name, kind in (
        ("sshd", "sshd", "daemon"),
        (
            r"postgres|postgresql|\S*postgis|\S*timescale\w*|\S*pgvector",
            "postgres",
            "database",
        ),
        (r"redis\S*|valkey\S*", "redis", "database"),
        (r"mysqld?|mariadbd?", "mysql", "database"),
        (r"mongod?b?", "mongodb", "database"),
        (r"rabbitmq\S*|beam\.smp", "rabbitmq", "database"),
        ("memcached", "memcached", "database"),
        ("influxd|clickhouse\\S*|qdrant|elasticsearch", "", "database"),
        (
            "nginx|caddy|ollama|prometheus|grafana|cupsd|dnsmasq|mosquitto",
            "",
            "daemon",
        ),
        ("httpd|apache2", "apache", "daemon"),
        ("smbd", "samba", "daemon"),
        (r"systemd-resolve\w*", "systemd-resolved", "daemon"),
        ("dockerd", "docker", "daemon"),
    )
]
# The node another adapter draws when code only imports the client of a database.
ENGINES = {
    "postgres": "PostgreSQL",
    "redis": "Redis",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "rabbitmq": "RabbitMQ",
}
CLIENTS = re.compile(
    r"""(?m)^\s*(?:import|from|use|using)\s+["']?(psycopg|asyncpg|redis|aioredis|pymysql|MySQLdb|pymongo|motor|pika)"""
    r"""|(?:require\(|from\s+|import\s+)["'](pg|ioredis|redis|mysql2?|mongodb|mongoose|amqplib)["']"""
)
CLIENT = {
    "psycopg": "postgres",
    "asyncpg": "postgres",
    "pg": "postgres",
    "redis": "redis",
    "aioredis": "redis",
    "ioredis": "redis",
    "pymysql": "mysql",
    "MySQLdb": "mysql",
    "mysql": "mysql",
    "mysql2": "mysql",
    "pymongo": "mongodb",
    "motor": "mongodb",
    "mongodb": "mongodb",
    "mongoose": "mongodb",
    "pika": "rabbitmq",
    "amqplib": "rabbitmq",
}
# Whoever runs as another user keeps its ports private, so a usual port and a running program must agree.
USUAL = {
    22: "sshd",
    53: "dnsmasq",
    80: "nginx",
    139: "smbd",
    443: "nginx",
    445: "smbd",
    631: "cupsd",
    3306: "mysqld",
    5432: "postgres",
    6379: "redis-server",
    11211: "memcached",
    11434: "ollama",
    27017: "mongod",
}
INTERPRETER = re.compile(
    r"^(python[\d.]*|pypy[\d.]*|node|nodejs|bun|deno|ruby|perl|php|java|uv|npx|tsx|bash|sh|dash|zsh|fish|env)$"
)
SHELL = re.compile(r"^-?(bash|sh|dash|zsh|fish|env|sudo|npm.*|npx|uv)$")
CONFIG = (
    ".yml",
    ".yaml",
    ".toml",
    ".ini",
    ".conf",
    ".cfg",
    ".properties",
    ".service",
    ".timer",
    ".socket",
)
# Most JSON is data, so only files that are named like settings count.
SETTINGS = re.compile(
    r"(?i)(^|[/._-])(config|settings|options|server|launch)[\w.-]*\.json$"
)
COMPOSE = re.compile(r"(^|/)(docker-)?compose[\w.-]*\.ya?ml$")
LOCK = re.compile(r"(^|/)(package-lock|composer|[\w-]+\.lock)\b")
TEST = re.compile(r"(^|/)(tests?/|test_)|[._](test|spec)\.")
COMMENT = ("#", "//", "*", "/*", "--", "<!--")
HERE = re.compile(
    r"""(?i)(?:\blocalhost|(?<![\d.])127(?:\.\d+){3}|(?<![\d.])0\.0\.0\.0|\[::1?\])["']?\s*[:,]\s*(?:port\s*=\s*)?["']?(\d{2,5})(?![\w.])"""
)
PORT = re.compile(
    r"""(?i)(?:\b|_)port\b["']?\s*(?::\s*int\s*)?[:=,]\s*(?:int\()?["']?(\d{2,5})\b|--?[\w-]*port[= ]["']?(\d{2,5})\b"""
)
SOCKET = re.compile(r"(?<![\w.])(/(?:var/run|run|tmp|var/lib)/[\w./@-]+)")
UNIT = re.compile(r"\b(systemctl|journalctl)\b")
SERVES = re.compile(
    r"(?i)\b(listen|bind|serve|server|run|expose|make_server)\w*\s*\(|HTTPServer|0\.0\.0\.0|--bind|uvicorn|gunicorn"
)
PRIVATE = re.compile(r"(?i)pass|token|secret|credential|auth|api.?key|private|\bpwd\b")
MONTH = 30 * 86400
SETTLED = 60  # Seconds a process of the project has to live before it is drawn
GONE = 45  # Seconds a service may be away, such as during a restart, before that is an alert
MOST_LINKS = 30


def mentions(path, text):
    """Ports, sockets and units a file names, as (line, kind, value, whether it serves there)."""
    found = []
    for i, line in enumerate(text.splitlines(), 1):
        if len(line) > 2000 or line.lstrip().startswith(COMMENT):
            continue
        serves = bool(SERVES.search(line))
        near = {int(p) for p in HERE.findall(line)}
        found += [(i, "here", p, serves) for p in near]
        if "port" in line.lower():
            ports = {int(a or b) for a, b in PORT.findall(line)}
            found += [(i, "port", p, serves) for p in ports - near]
        if "/run/" in line or "/tmp/" in line or "/var/lib/" in line:
            found += [(i, "socket", s, serves) for s in SOCKET.findall(line)]
        if UNIT.search(line):
            found += [
                (i, "unit", w, False)
                for w in set(re.findall(r"[\w@-]+(?:\.[\w-]+)*", line))
            ]
    found += [
        (text.count("\n", 0, m.start(m.lastindex)) + 1, "client", m[1] or m[2], False)
        for m in CLIENTS.finditer(text)
    ]
    return found


def private(args):
    """A command line without the values of passwords, tokens and keys."""
    shown, hide = [], False
    for arg in args:
        flag, equals, _ = arg.partition("=")
        if hide:
            arg = "…"
        elif equals and PRIVATE.search(flag):
            arg = flag + "=…"
        elif SECRET.search(arg):
            arg = "…"
        hide = not equals and arg.startswith("-") and bool(PRIVATE.search(arg))
        shown.append(re.sub(r"://[^/@\s]*@", "://…@", arg))
    return " ".join(shown)[:300]


def script(args):
    """What an interpreter was told to run: a file, or a module written as one."""
    rest = iter(args[1:])
    for arg in rest:
        if arg == "-m":
            return next(rest, "").replace(".", "/"), True
        if arg in ("-c", "-e", "--eval", "-lc", "-ic"):
            return "", False
        if not arg.startswith("-"):
            return arg, False
    return "", False


def program(process):
    """The name to show for a process, or nothing for a bare shell, which only passes things on."""
    first = process.args[0]
    if first.endswith(".so"):
        return process.name  # A program that hides behind the loader
    base = first.split(":")[0] if ": " in first else first.rsplit("/", 1)[-1]
    if INTERPRETER.match(base) or SHELL.match(base):
        inner, module = script(process.args)
        if inner:
            return inner.replace("/", ".") if module else inner.rsplit("/", 1)[-1]
        return "" if SHELL.match(base) else base
    return base.split()[0] if base.strip() else process.name


def recognized(*names):
    for name in names:
        base = (name or "").rsplit("/", 1)[-1]
        for test, plain, kind in KNOWN:
            if hit := test.match(base):
                return plain or hit[0].lower(), kind
    return None


def counted(nodes, box, word):
    n = sum(one.get("parent") == box for one in nodes.values())
    return f"{n} {word}{'' if n == 1 else 's'}"


def slug(text):
    """Ids read like paths, so a name inside one cannot hold their separators."""
    return re.sub(r"[/:\s]+", "-", text).strip("-") or "unnamed"


def when(text):
    """A schedule in words where that is easy, and as written where it is not."""
    m = re.match(r"^(\d+) (\d+) \* \* \*$", text)
    if m:
        return f"Every day at {int(m[2]):02}:{int(m[1]):02}"
    plain = {
        "@reboot": "At every start",
        "@hourly": "Every hour",
        "@daily": "Every day",
        "@weekly": "Every week",
        "@monthly": "Every month",
    }
    text = re.sub(r"^Calendar=", "", text)
    m = re.match(r"^(\w+?)U?Sec=(.+)$", text)
    if m:
        return (
            f"Every {m[2]}"
            if "active" in m[1].lower()
            else f"{m[2]} after {m[1].lower()}"
        )
    if text == "*-*-* *:00:00":
        return "Every hour"
    if m := re.match(r"^\*-\*-\* \*:00/(\d+):00$", text):
        return f"Every {m[1]} min"
    m = re.match(r"^\*-\*-\* (\d\d:\d\d)(:00)?$", text)
    return f"Every day at {m[1]}" if m else plain.get(text, text)


def runs(process, roots):
    """The project a process belongs to and the file it runs, because its command names a file there.

    A process that was only started from the folder, such as a shell or an editor, does not count.
    """
    if not process.args:
        return None
    base = process.args[0].rsplit("/", 1)[-1]
    options = []
    if INTERPRETER.match(base):
        inner, module = script(process.args)
        if module:
            options = [f"{inner}.py", f"{inner}/__main__.py"]
        elif inner:
            options = [inner]
    for option in [*options, process.args[0]]:
        if "/" not in option and option not in options:
            continue  # Found through PATH
        path = posixpath.normpath(posixpath.join(process.cwd or "/", option))
        homes = [(len(str(r)), n) for n, r in roots.items() if path.startswith(f"{r}/")]
        if homes and Path(path).exists():
            size, name = max(homes)
            file = path[size + 1 :]
            # A tool from the project's virtual environment runs for it, but is not its code.
            own = not any(d.startswith(".") or d in store.SKIP for d in file.split("/"))
            return name, file if own else ""
    return None


class Services(Adapter):
    name = "services"
    title = "System services"
    about = "What this project needs from this computer: open ports, databases, daemons, timers and live connections"
    files = tuple("*" + e for e in CONFIG)
    blueprint = Blueprint("services", __name__)

    def __init__(self):
        self.machine = Machine()
        self.lock = threading.RLock()
        self.home = None  # The data folder that the memory below was read from
        self.seen = (0, None)
        self.forget()

    def forget(self):
        self.memory = {"services": {}, "links": {}}
        self.needs, self.ports, self.shape, self.missing = {}, {}, {}, {}
        self.saved = 0

    def problem(self):
        return "" if (PROC / "net/tcp").exists() else "Needs Linux"

    # What is there now

    def now(self, fresh=10):
        """The services on this computer, looked up at most every few seconds however many ask."""
        with self.lock:
            if self.home != store.HOME:
                self.forget()
                self.home, self.seen = store.HOME, (0, None)
                path = self.home / "services.json"
                if path.exists():
                    self.memory |= json.loads(path.read_text())
            at, view = self.seen
            if not view or time.monotonic() - at > fresh:
                view = self.view(self.machine.look(), store.projects())
                self.seen = (time.monotonic(), view)
                self.remember(view)
            return view

    def view(self, look, roots):
        """Turn ports and processes into services, and find which project owns what."""
        owned = {}
        for p in look.processes.values():
            # A process never changes what it runs, so each is worked out once.
            if getattr(p, "asked", None) != roots:
                p.asked, p.home = roots, runs(p, roots)
            if p.home:
                owned[p.pid] = p.home
        children = defaultdict(list)
        for p in look.processes.values():
            children[p.parent].append(p.pid)
        todo = list(owned)
        while todo:
            pid = todo.pop()
            for child in children[pid]:
                if child not in owned:
                    owned[child] = (owned[pid][0], "")
                    todo.append(child)
        found, seat = {}, {}
        for n in look.listeners:
            if n.udp and n.port >= 1024:
                continue  # Mostly browsers and calls, which take a new one every minute
            self.listener(look, n, found, seat, owned)
        return SimpleNamespace(look=look, owned=owned, found=found, seat=seat)

    def listener(self, look, n, found, seat, owned):
        process = look.processes.get(n.pid) or self.guess(look, n)
        container = look.containers.get(n.port)
        fixed = n.port < look.ephemeral
        unit = None
        if container:
            key, label = f"docker-{container[0]}", container[0]
            known = recognized(container[1]) or ("", "daemon")
            process = None
        elif isinstance(process, str):
            # Only the unit is known, because systemd listens for it or it runs as another user.
            unit, process = look.units.get(process), None
            label = (unit.id if unit else "").removesuffix(".service")
            label = {"ssh": "sshd"}.get(label, label)
            key, known = label, recognized(label) or (label, "daemon")
        elif process:
            label = program(process) or process.name
            unit = look.units.get(process.unit)
            if unit and unit.main != process.pid:
                main = look.processes.get(unit.main)
                unit = unit if main and program(main) == label else None
            known = recognized(label, process.args[0].split(":")[0])
            if not known and unit:
                known = (unit.id.removesuffix(".service"), "daemon")
            elif not known and process.pid in owned:
                known = (label, "daemon")
            key = unit.id.removesuffix(".service") if unit else ""
            key = key or (known[0] if known else label)
            if not known and fixed:
                key += f"-{n.port}"
        else:
            key, label, known = f"port-{n.port}", "", None
        node = f"@service/{slug(key)}"
        one = found.setdefault(
            node,
            {
                "id": node,
                "name": (known and known[0]) or label or "Unknown program",
                "kind": known[1] if known else "daemon",
                "known": bool(known),
                "ports": [],
                "command": private(process.args)
                if process
                else private(unit.args)
                if unit
                else "",
                "unit": unit.id if unit else "",
                "boot": bool(unit and unit.boot),
                "image": container[1] if container else "",
                "since": process.since if process else 0,
            },
        )
        if fixed and n.port not in one["ports"]:
            one["ports"] = sorted([*one["ports"], n.port])
        if process:
            seat[process.pid] = node

    def guess(self, look, n):
        """Who listens when the kernel will not say: a socket unit, a command that names the port, or the user."""
        if n.pid:
            return None
        ending = f":{n.port}"
        for unit in look.units.values():
            if any(a.endswith(ending) for a in unit.listen) and unit.starts:
                return unit.starts[0]
        theirs = [p for p in look.processes.values() if p.uid == n.uid]
        exact = re.compile(rf"(^|[:=]){n.port}$")
        for p in theirs:
            if any(exact.search(a) for a in p.args[1:]):
                return p
        if n.uid:
            mains = {p.pid: p for p in theirs}
            units = [u for u in look.units.values() if u.main in mains]
            if len(units) == 1:
                return mains[units[0].main]
        usual = USUAL.get(n.port)
        return next((p for p in theirs if usual and program(p) == usual), None)

    # What was there before

    def remember(self, view):
        """Keep services and connections, so one that stops is shown as down instead of vanishing."""
        now, before = time.time(), json.dumps(self.memory["services"], sort_keys=True)
        services, links = self.memory["services"], self.memory["links"]
        for node, one in view.found.items():
            if one["ports"]:
                services[node] = {k: v for k, v in one.items() if k != "since"}
        changed = before != json.dumps(services, sort_keys=True)
        where = {
            port: node for node, one in view.found.items() for port in one["ports"]
        }
        for pid, host, port in view.look.links:
            if pid not in view.owned:
                continue
            target = f"@remote/{slug(host)}-{port}" if host else where.get(port)
            source = self.source(view, pid)
            if not target or not source or target == source:
                continue
            mine = links.setdefault(view.owned[pid][0], {})
            key = f"{source}\n{target}"
            changed |= key not in mine
            mine[key] = {
                "first": mine.get(key, {}).get("first", now),
                "last": now,
                "host": host,
                "port": port,
            }
        for mine in links.values():
            old = [k for k, v in mine.items() if v["last"] < now - MONTH]
            changed |= bool(old)
            for key in old:
                del mine[key]
        if changed or now - self.saved > 900:
            self.saved = now
            path = self.home / "services.json"
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.memory))
            tmp.replace(path)

    def source(self, view, pid):
        """Where an arrow of a process starts: the file it runs, or that of the one that started it."""
        project = view.owned[pid][0]
        while pid in view.owned and view.owned[pid][0] == project:
            file = view.owned[pid][1]
            if file and file.rsplit(".", 1)[-1] in store.LANG:
                return file
            if pid in view.seat:
                return view.seat[pid]
            pid = view.look.processes[pid].parent
        return None

    # What it means for one project

    def tree(self, view, project):
        """The processes of a project as nested nodes: {id: (parent, pids)}."""
        mine = {p for p, (name, _) in view.owned.items() if name == project}
        at, nodes = {}, {}

        def place(pid):
            if pid in at:
                return at[pid]
            process = view.look.processes[pid]
            above = place(process.parent) if process.parent in mine else None
            label = program(process)
            node = view.seat.get(pid)
            unit = view.look.units.get(process.unit)
            if not node and unit and unit.main == pid:
                node = f"@run/{slug(unit.id)}"
            elif not node and label:
                if time.time() - process.since < SETTLED:
                    label = ""
                else:
                    node = f"@run/{slug(label)}"
            if not node:
                at[pid] = above  # A shell in between passes its children up.
                return above
            at[pid] = node
            # A program that starts itself again is one node, and never its own parent.
            line, up = {node}, above
            while up in nodes and up not in line:
                line.add(up)
                up = nodes[up][0]
            if node not in nodes:
                nodes[node] = (None if above == node or up in line else above, [])
            nodes[node][1].append(pid)
            return node

        for pid in sorted(mine):
            place(pid)
        return nodes

    def sketch(self, view, project):
        """What decides how the map looks, without the times that pass."""
        ports = self.ports.get(project, set())
        near = sorted(
            n for n, one in view.found.items() if ports.intersection(one["ports"])
        )
        links = sorted(self.memory["links"].get(project, {}))
        tree = sorted((n, up or "") for n, (up, _) in self.tree(view, project).items())
        return digest(json.dumps([near, links, tree]))

    def map(self, place):
        view, project = self.now(), place.project
        names = store.settings().get("names", {})
        services = self.memory["services"] | view.found
        where = {}
        for node, one in services.items():
            for port in one["ports"]:
                if port not in where or node in view.found:
                    where[port] = node
        tree = self.tree(view, project)
        compose = any(COMPOSE.search(p) for p in place.files)
        nodes, edges, needs = {}, {}, set()

        def draw(node, one, parent=None):
            if node in nodes:
                return node
            chosen = names.get(node)
            known = one["known"] or bool(chosen)
            ports = one["ports"]
            name = chosen or one["name"]
            if not known and ports:
                name += f" :{ports[0]}"
            engine = one["name"] if one["name"] in ENGINES else None
            facts = [
                ["Ports", ", ".join(map(str, ports))],
                ["Command", one["command"]],
                ["Image", one["image"]],
                ["Unit", one["unit"]],
                ["Starts at boot", "Yes" if one["boot"] else ""],
                ["Found as", one["name"] if chosen else ""],
            ]
            nodes[node] = {
                "id": node,
                "kind": one["kind"],
                "name": name,
                "service": node,
                "unknown": not known,
                "aka": [
                    *(
                        f"@host/{h}:{p}"
                        for p in ports
                        for h in ("localhost", "127.0.0.1", "0.0.0.0")
                    ),
                    *([f"@db/{ENGINES[engine]}"] if engine and not compose else []),
                ],
                "caption": f"Port {ports[0]}" if ports else "On this computer",
                "facts": [f for f in facts if f[1]],
                **({"parent": parent} if parent else {"side": True}),
            }
            return node

        # What the project runs by itself, with helpers inside the program that started them.
        group = "@run" if len(tree) > 1 else None
        for node, (above, pids) in tree.items():
            one = view.found.get(node)
            if one:
                draw(node, one, above or group)
            else:
                first = view.look.processes[min(pids)]
                unit = view.look.units.get(first.unit)
                unit = unit if node == f"@run/{slug(first.unit)}" else None
                nodes[node] = {
                    "id": node,
                    "kind": "daemon",
                    "name": names.get(node)
                    or (
                        unit.id.removesuffix(".service")
                        if unit
                        else program(first) or first.name
                    ),
                    "service": node,
                    "caption": "Running",
                    "facts": [
                        ["Command", private(first.args)],
                        *([["Unit", unit.id]] if unit else []),
                    ],
                    **(
                        {"parent": above or group} if above or group else {"side": True}
                    ),
                }
            if len(pids) > 1:
                nodes[node]["facts"].append(["Processes", str(len(pids))])
            for pid in pids:
                file = view.owned[pid][1]
                if file and file.rsplit(".", 1)[-1] in store.LANG:
                    edges[node, file] = ["runs"]
        self.scheduled(place, view, nodes, edges, draw, tree)

        # What the code and its config name.
        mentioned, own = set(), set(tree)
        files = place.code + [
            p
            for p in place.files
            if (p.endswith(CONFIG) or SETTINGS.search(p))
            and not COMPOSE.search(p)
            and not LOCK.search(p)
        ]
        units = {one["unit"]: node for node, one in services.items() if one["unit"]}
        running = defaultdict(list)
        for node, one in view.found.items():
            running[one["name"]].append(node)
        for path, found in place.each(files, mentions):
            if TEST.search(path):
                continue
            text = None
            for line, kind, value, serves in found:
                target = None
                if kind in ("here", "port"):
                    mentioned.add(value)
                    target = where.get(value)
                    if target and target not in own and serves:
                        continue  # The code would serve there itself, and something else has the port.
                    if target and kind == "port" and target not in own:
                        # A bare port can be on any computer. Only a database that the file also
                        # names is likely to be the one here.
                        text = place.text(path).lower() if text is None else text
                        if (
                            services[target]["kind"] != "database"
                            or services[target]["name"].lower() not in text
                        ):
                            target = None
                    elif (
                        kind == "here"
                        and not target
                        and not serves
                        and path.rsplit(".", 1)[-1] in store.LANG
                    ):
                        target = f"@service/port-{value}"
                        services[target] = {
                            "name": f"Port {value}",
                            "kind": "daemon",
                            "known": True,
                            "ports": [value],
                            "command": "",
                            "unit": "",
                            "boot": False,
                            "image": "",
                        }
                elif kind == "socket":
                    target = self.at_socket(view, value, units)
                elif kind == "unit":
                    target = units.get(value) or units.get(value + ".service")
                elif kind == "client" and not compose:
                    options = running[CLIENT[value]]
                    target = options[0] if len(options) == 1 else None
                if not target:
                    continue
                draw(target, services[target])
                listens = serves and target in own
                word = (
                    "listens"
                    if listens
                    else "manages"
                    if kind == "unit"
                    else "connects to"
                )
                edges.setdefault((place.owner(path, line), target), [word])
                if not listens:
                    needs.add(target)

        # What its processes were seen to connect to, which the code may not show.
        links = sorted(
            self.memory["links"].get(project, {}).items(), key=lambda i: -i[1]["last"]
        )
        remote = 0
        for key, link in links:
            source, target = key.split("\n")
            if not source.startswith("@") and source not in place.files:
                continue  # The file is gone, or never was part of the project.
            if link["host"]:
                remote += 1
                if remote > MOST_LINKS:
                    continue
                at = link["host"]
                nodes[target] = {
                    "id": target,
                    "kind": "external",
                    "name": f"[{at}]:{link['port']}"
                    if ":" in at
                    else f"{at}:{link['port']}",
                    "parent": "@remote",
                    "caption": "Seen in use",
                    "facts": [["First seen", time.strftime("%Y-%m-%d %H:%M", time.localtime(link["first"]))]],
                }  # fmt: skip
                nodes["@remote"] = {
                    "id": "@remote",
                    "kind": "files",
                    "name": "Other computers",
                    "caption": "Seen in use",
                    "side": True,
                }
            elif target in services:
                draw(target, services[target])
                needs.add(target)
            else:
                continue
            if source.startswith("@") and source not in nodes:
                if source not in services:
                    continue
                draw(source, services[source])
            if not any(b == target and a.split(":")[0] == source for a, b in edges):
                edges[source, target] = ["connects to", True]

        if any(n.get("parent") == "@run" for n in nodes.values()):
            nodes["@run"] = {
                "id": "@run",
                "kind": "files",
                "name": "Running from this project",
                "caption": counted(nodes, "@run", "item"),
                "side": True,
            }
        self.computer(view, nodes, draw)
        self.needs[project] = needs
        self.ports[project] = mentioned
        self.shape[project] = self.sketch(view, project)
        return list(nodes.values()), [[a, b, *what] for (a, b), what in edges.items()]

    def at_socket(self, view, path, units):
        """The service behind a socket file, through its process or the unit that opened it."""
        path = re.sub(r"^/var/run/", "/run/", path)
        pid = view.look.sockets.get(path) or view.look.sockets.get("/var" + path)
        if pid in view.seat:
            return view.seat[pid]
        for unit in view.look.units.values():
            if path in unit.listen and unit.starts:
                return units.get(unit.starts[0])
        return None

    def scheduled(self, place, view, nodes, edges, draw, tree):
        """Units, timers and cron jobs that run something of this project, also when they are idle."""
        root, units = str(place.root), view.look.units
        drawn = {n.get("service") for n in nodes.values()}
        of = {one["unit"]: node for node, one in view.found.items() if one["unit"]}

        def files(args, cwd=""):
            """The files of this project on a command line."""
            process = SimpleNamespace(args=args, cwd=cwd or "/")
            if args and (hit := runs(process, {place.project: place.root})):
                yield hit[1]
            for arg in args[1:]:
                if arg.startswith(root + "/") and Path(arg).is_file():
                    yield str(Path(arg).relative_to(place.root))

        mine = {}
        for unit in units.values():
            if unit.args and (unit.boot or unit.state in ("active", "failed")):
                hits = list(files(unit.args, unit.cwd))
                if hits:
                    mine[unit.id] = hits
        triggers = {s: u for u in units.values() if u.when for s in u.starts}
        for unit in units.values():
            # A service that a timer starts is idle most of the time, and still part of the project.
            if unit.id in triggers and unit.args and unit.id not in mine:
                hits = list(files(unit.args, unit.cwd))
                if hits:
                    mine[unit.id] = hits
        for name, hits in mine.items():
            unit, node = units[name], of.get(name)
            if node not in drawn:
                node = f"@run/{slug(name)}"
            if node not in nodes:
                # Runs of the same template belong together.
                template = name.split("@")[0] if "@" in name else ""
                parent = f"@run/{slug(template)}@" if template else "@run"
                if template:
                    nodes[parent] = {
                        "id": parent,
                        "kind": "files",
                        "name": f"{template}@",
                        "parent": "@run",
                    }
                nodes[node] = {
                    "id": node,
                    "kind": "daemon",
                    "name": name.removesuffix(".service").split("@")[-1],
                    "unit": name,
                    "parent": parent,
                    "caption": "Service",
                    "facts": [["Command", private(unit.args)], ["Unit", name]],
                }
            for file in hits:
                if file.rsplit(".", 1)[-1] in store.LANG:
                    edges.setdefault((node, file), ["runs"])
            if timer := triggers.get(name):
                at = self.timer(nodes, timer.id, timer.when, private(unit.args), "@run")
                edges[at, node] = ["starts"]
        for job in view.look.jobs:
            for file in dict.fromkeys(files(job.args)):
                name = file.rsplit("/", 1)[-1]
                at = self.timer(nodes, name, [job.when], private(job.args), "@run", job)
                if file.rsplit(".", 1)[-1] in store.LANG:
                    edges[at, file] = ["runs"]

    def timer(self, nodes, name, schedule, shown, parent, job=None):
        extra = "-" + digest(shown + schedule[0])[:6] if job and schedule else ""
        node = f"@timer/{slug(name)}{extra}"
        nodes[node] = {
            "id": node,
            "kind": "timer",
            "shape": "pill",
            "name": name.removesuffix(".timer"),
            "parent": parent,
            "caption": when(schedule[0])[:34] if schedule else "Timer",
            "facts": [
                ["Runs", shown],
                ["When", "; ".join(schedule) or "Not scheduled"],
                ["Set in", job.source if job else name],
            ],
        }
        return node

    def computer(self, view, nodes, draw):
        """Everything else that listens or starts at boot, in one closed box."""
        rest = [n for n in view.found if n not in nodes]
        for node in rest:
            draw(node, view.found[node], "@machine/ports")
        taken = {one["unit"] for one in view.found.values()}
        taken |= {n.get("unit") for n in nodes.values()}
        boot = []
        for unit in view.look.units.values():
            if not unit.boot or unit.id in taken:
                continue
            if unit.when or unit.id.endswith(".timer"):
                target = view.look.units.get((unit.starts or [""])[0])
                node = f"@timer/{slug(unit.id)}"
                if node not in nodes:
                    boot.append(
                        self.timer(
                            nodes,
                            unit.id,
                            unit.when,
                            private(target.args) if target else "",
                            "@machine/boot",
                        )
                    )
            elif unit.args:
                node = f"@boot/{slug(unit.id)}"
                nodes[node] = {
                    "id": node,
                    "kind": "daemon",
                    "name": unit.id.removesuffix(".service"),
                    "unit": unit.id,
                    "parent": "@machine/boot",
                    "caption": "Service",
                    "facts": [
                        ["What", unit.about],
                        ["Command", private(unit.args)],
                        ["Unit", unit.id],
                    ],
                }
                boot.append(node)
        for job in view.look.jobs:
            name = job.args[0].rsplit("/", 1)[-1] if job.args else "job"
            shown = private(job.args)
            node = f"@timer/{slug(name)}-{digest(shown + job.when)[:6]}"
            if node not in nodes:
                boot.append(
                    self.timer(nodes, name, [job.when], shown, "@machine/boot", job)
                )
        for node in [*rest, *boot]:
            nodes[node]["aside"] = True
        for key, title, held in (
            ("ports", "Listening", rest),
            ("boot", "Started at boot", boot),
        ):
            if held:
                nodes[f"@machine/{key}"] = {
                    "id": f"@machine/{key}",
                    "kind": "files",
                    "name": title,
                    "parent": "@machine",
                }
        if rest or boot:
            nodes["@machine"] = {
                "id": "@machine",
                "kind": "files",
                "name": "This computer",
                "caption": f"{len(rest)} more listening",
                "side": True,
            }

    # Keeping up

    def tick(self, registry):
        view = self.now(5)
        moved = [
            name
            for name, shape in self.shape.items()
            if name in registry and shape != self.sketch(view, name)
        ]
        self.watch(view, registry)
        return moved

    def watch(self, view, registry):
        """Raise an alert when something the code depends on goes away, and close it when it is back."""
        now, away = time.time(), {}
        if now - view.look.booted < 300:
            return  # Services come up one by one after a start.
        with store.database() as db:
            for project, needs in self.needs.items():
                for node in needs if project in registry else ():
                    one = self.memory["services"].get(node)
                    if not one or node in view.found:
                        continue
                    since = away[project, node] = self.missing.get((project, node), now)
                    if now - since >= GONE:
                        name = store.settings().get("names", {}).get(node, one["name"])
                        store.alert(
                            db,
                            project,
                            "Service down",
                            f"{name} no longer listens on port {one['ports'][0]}, and this project uses it",
                            node=node,
                        )
            for project, node in db.execute(
                "select project,node from alerts where kind='Service down' and resolved is null"
            ).fetchall():
                if node in view.found or node not in self.needs.get(project, {node}):
                    store.settle(db, project, "Service down", node)
        self.missing = away

    def live(self, project, nodes):
        view, result = self.now(15), {}
        needs = self.needs.get(project, set())
        tree = self.tree(view, project)
        for n in nodes:
            node = n.get("service")
            if n.get("unit"):
                unit = view.look.units.get(n["unit"])
                state = unit.state if unit else "gone"
                result[n["id"]] = {
                    "tone": {"active": "ok", "failed": "bad"}.get(state, "off"),
                    "text": {"active": "Active", "failed": "Failed"}.get(state, "Idle"),
                }
            elif node in view.found:
                one = view.found[node]
                port = f", port {one['ports'][0]}" if one["ports"] else ""
                up = f"Up {ago(one['since'])}" if one["since"] else "Up"
                result[node] = {
                    "tone": "ok",
                    "text": up.replace("now", "just now") + port,
                }
            elif node in tree:
                since = min(view.look.processes[p].since for p in tree[node][1])
                result[node] = {"tone": "ok", "text": f"Up {ago(since)}"}
            elif node:
                before = node in self.memory["services"]
                result[node] = {
                    "tone": "bad" if before and node in needs else "off",
                    "text": "Down" if before and node in needs else "Not running",
                }
        return result


@Services.blueprint.post("/rename")
def rename():
    """Give a service a name of your own, or take it back with an empty one."""
    q = request.get_json()
    roots, node = store.projects(), str(q["node"])
    name = " ".join(str(q["name"]).split())
    if q["project"] not in roots or not node.startswith(("@service/", "@run/")):
        abort(404)
    if len(name) > 40:
        abort(400)

    def change(data):
        names = data.setdefault("names", {})
        names.pop(node, None)
        if name:
            names[node] = name

    store.configure(change)
    layers.survey(q["project"], roots[q["project"]], "services")
    layers.refresh([n for n in roots if n != q["project"]])
    return "", 204


ADAPTER = Services()
