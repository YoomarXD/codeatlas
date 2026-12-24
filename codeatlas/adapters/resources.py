"""Maps what code uses that is not code: assets, scenes, config, data files, databases and services."""

import contextlib
import mimetypes
import posixpath
import re
import sqlite3
from collections import defaultdict

from flask import Blueprint, abort, jsonify, request, send_file

from ..layers import Adapter, Place, drawn, human
from ..store import projects
from ..structure import SECRET

KINDS = {
    "image": "png jpg jpeg webp gif bmp tga svg ico psd hdr exr dds",
    "audio": "wav ogg mp3 flac opus aac mid",
    "video": "mp4 webm mov ogv mkv",
    "model": "glb gltf fbx obj dae blend stl 3mf step stp usd usdz vox",
    "font": "ttf otf woff woff2 fnt",
    "scene": "tscn scn unity prefab",
    "material": "tres res mat material shader gdshader glsl vert frag hlsl wgsl anim controller asset",
    "page": "html htm css scss",
    "data": "csv tsv xlsx parquet sqlite sqlite3 db sql xml npy npz pkl onnx jsonl package pck pak",
    "config": "json yaml yml toml ini cfg conf env properties godot",
}
KIND = {ext: kind for kind, list_ in KINDS.items() for ext in list_.split()}
WHAT = {"config": "reads", "data": "reads", "page": "shows"}
EXT = "|".join(sorted(KIND, key=len, reverse=True))
QUOTED = re.compile(
    rf"""(["'`])((?:(?!\1)[^\n\\]){{0,240}}?\.(?:{EXT}))(?:[?#][^"'`\n]*)?\1"""
)
BARE = re.compile(rf"""(?<![\w./-])([\w./-]+\.(?:{EXT}))(?![\w/-])""")
UID = re.compile(r"uid://\w+")
GUID = re.compile(r"\bguid: ([0-9a-f]{32})")
SCENE = re.compile(r"^\s*(?:- )?path: (\S.*)$", re.MULTILINE)
CSS = re.compile(rf"""(?:url\(|src=|href=)["']?([^"')\s>]+\.(?:{EXT}))""")
# A line that opens a file, for names that are not in the project folder.
OPENS = re.compile(
    r"""(?i)\b(open|read|write|load|save|connect|join|path|sqlite)|/ ?["']"""
)
URL = re.compile(
    r"\b(https?|wss?|grpc|postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?|mqtts?)"
    r"(?:\+\w+)?://(?:[^\s\"'`/@]*@)?([a-zA-Z0-9][\w.-]*)(:\d+)?"
)
ENGINES = {
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "mysql": "MySQL",
    "mariadb": "MySQL",
    "mongodb": "MongoDB",
    "mongodb+srv": "MongoDB",
    "redis": "Redis",
    "rediss": "Redis",
    "amqp": "RabbitMQ",
    "amqps": "RabbitMQ",
    "mqtt": "MQTT",
    "mqtts": "MQTT",
}
CLIENTS = [
    (re.compile(rf"^(?:{names})(?:[./]|$)"), kind, title)
    for names, kind, title in (
        (
            "psycopg2?|asyncpg|pg|Npgsql|github.com/lib/pq|github.com/jackc/pgx",
            "database",
            "PostgreSQL",
        ),
        ("pymongo|motor|mongodb|mongoose|MongoDB.Driver", "database", "MongoDB"),
        ("redis|ioredis|aioredis", "database", "Redis"),
        (
            "sqlite3|better-sqlite3|aiosqlite|rusqlite|Microsoft.Data.Sqlite",
            "database",
            "SQLite",
        ),
        ("pymysql|MySQLdb|mysql2?", "database", "MySQL"),
        ("pika|amqplib", "database", "RabbitMQ"),
        ("boto3|botocore|@aws-sdk|aws-sdk", "external", "Amazon Web Services"),
        ("stripe|Stripe", "external", "Stripe"),
        ("openai", "external", "OpenAI"),
        ("anthropic|@anthropic-ai", "external", "Anthropic"),
        ("google.generativeai|google.genai|@google/genai", "external", "Google AI"),
        ("ollama", "external", "Ollama"),
        ("firebase_admin|firebase", "external", "Firebase"),
        ("supabase|@supabase", "external", "Supabase"),
        ("twilio", "external", "Twilio"),
        ("sentry_sdk|@sentry", "external", "Sentry"),
        ("telegram|telebot|telethon", "external", "Telegram"),
    )
]
IMPORT = re.compile(
    r"""(?m)^\s*(?:from|import|using|use)\s+([\w][\w.]*)|(?:\bfrom|\brequire\(|\bimport\(?)\s*["']([@\w][\w./@-]*)["']"""
)
# Addresses that only name a format or fill an example.
NOT_SERVICES = re.compile(
    r"(?i)(^|\.)(w3\.org|schema\.org|json-schema\.org|example\.\w+|xmlsoap\.org|openxmlformats\.org|spdx\.org|"
    r"opensource\.org|creativecommons\.org|apache\.org|gnu\.org|mozilla\.org|invalid|test)$|^schemas\."
)
LOCAL = ("localhost", "127.0.0.1", "0.0.0.0")
TEST = re.compile(r"(^|/)(tests?/|test_)|[._](test|spec)\.")
COMMENT = ("#", "//", "*", "/*", "--", "<!--")
MOST = 4000
# How a text file is highlighted, by its ending.
SPOKEN = {
    "json": "json webmanifest",
    "yaml": "yaml yml unity prefab mat asset controller anim",
    "ini": "toml ini cfg conf env properties godot tscn tres",
    "xml": "xml html htm svg dae",
    "css": "css scss",
    "sql": "sql",
    "cpp": "gdshader shader glsl vert frag hlsl wgsl",
    "": "csv tsv jsonl fnt material txt",
}
SPEAKS = {ext: name or None for name, list_ in SPOKEN.items() for ext in list_.split()}
# A setting whose value is nobody's business. The line stays, without the value.
PRIVATE = re.compile(
    r"""(?im)^([ \t]*+(?:-[ \t]+|export[ \t]+|<)?["']?[\w.-]*"""
    r"""(?:pass(?:word|wd|phrase)?|secret|token|credential|private|api[_-]?key|access[_-]?key|auth(?!or)|dsn)"""
    r"""[\w.-]*["']?[ \t]*[:=>][ \t]*+)(?![{\[|>]|$)(.+?)(,?|</.*)[ \t]*$"""
)
LONGEST = 60_000


def literals(path, text):
    """Every file name and address in a code file, with its line."""
    files, services = [], []
    shell = path.endswith((".sh", ".bash"))
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(COMMENT) or len(line) > 4000:
            continue
        if "." in line:
            names = {m[1] for m in QUOTED.findall(line)}
            if shell:
                names |= set(BARE.findall(line))
            files += [(i, n, bool(OPENS.search(line))) for n in names]
        files += [(i, u, False) for u in UID.findall(line)]
        if "://" in line:
            services += [(i, *m) for m in URL.findall(line)]
    return files, services


def clients(path, text):
    """Database and service libraries this file imports."""
    if path.endswith(".go"):
        used = set(
            re.findall(
                r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"([\w./-]+)"', text, re.MULTILINE
            )
        )
    else:
        used = {a or b for a, b in IMPORT.findall(text)}
    return sorted(
        {
            (kind, title)
            for name in used
            for test, kind, title in CLIENTS
            if test.match(name)
        }
    )


def references(path, text):
    """What a scene, page or engine file points at: names, Godot uids and Unity guids."""
    ext = path.rsplit(".", 1)[-1]
    if KIND.get(ext) == "page":
        return sorted(set(CSS.findall(text)))
    found = set(re.findall(r'"((?:res|uid)://[^"]+)"', text)) | set(GUID.findall(text))
    if path.endswith("EditorBuildSettings.asset"):
        found |= set(SCENE.findall(text))
    if ext == "gltf":
        found |= set(re.findall(r'"uri"\s*:\s*"([^"]+\.\w+)"', text))
    return sorted(found)


def identity(path, text):
    """The uid or guid a file goes by, which engines use in place of its name."""
    if path.endswith(".meta"):
        return GUID.findall(text)[:1]
    return UID.findall(text[:600])[:1]


class Resources(Adapter):
    name = "resources"
    title = "Files and services"
    about = "Images, sounds, models, scenes, config, data files, databases and outside services your code uses"
    files = ("*.tscn", "*.tres", "*.godot", "*.unity", "*.prefab", "*.html", "*.css")
    blueprint = Blueprint("resources", __name__)

    def map(self, place):
        files = [p for p in place.files if p.rsplit(".", 1)[-1].lower() in KIND]
        by_name = defaultdict(list)
        for p in files + place.code:
            by_name[p.rsplit("/", 1)[-1]].append(p)
        known = set(files) | set(place.code)
        ids = self.identities(place, known)

        def find(name, near):
            """The file in this project that a name in the code means."""
            if name in ids:
                return ids[name]
            name = name.removeprefix("res://").removeprefix(str(place.root) + "/")
            if "://" in name:
                return None
            if "}" in name:
                name = name[name.rindex("}") + 1 :].lstrip("/")
            plain = posixpath.normpath(name.lstrip("/"))
            beside = posixpath.normpath(posixpath.join(posixpath.dirname(near), name))
            for option in (beside, plain):
                if option in known:
                    return option
            tail = plain.replace("../", "")
            hits = [
                p
                for p in by_name[tail.rsplit("/", 1)[-1]]
                if ("/" + p).endswith("/" + tail)
            ]
            top = [p for p in hits if p.split("/")[0] == near.split("/")[0]]
            return next((h[0] for h in (hits, top) if len(h) == 1), None)

        nodes, edges = {}, {}
        todo = []

        def file(path):
            node = f"@file/{path}"
            if node not in nodes:
                ext = path.rsplit(".", 1)[-1].lower()
                size = (place.root / path).stat().st_size
                nodes[node] = {
                    "id": node,
                    "kind": KIND[ext],
                    "name": path.rsplit("/", 1)[-1],
                    "path": path,
                    "caption": f"{ext.upper()}, {human(size)}",
                    "facts": [["File", path], ["Size", human(size)]],
                }
                todo.append(path)
            return node

        def end(path):
            """Code has a box of its own. Everything else needs one."""
            return path if path.rsplit(".", 1)[-1] in place_code else file(path)

        place_code = {p.rsplit(".", 1)[-1] for p in place.code}
        for path, (names, services) in place.each(place.code, literals):
            test = TEST.search(path)
            for line, name, opened in names:
                target = find(name, path)
                if target and target not in place.code:
                    who = place.owner(path, line)
                    kind = KIND[target.rsplit(".", 1)[-1].lower()]
                    edges[who, file(target)] = WHAT.get(kind, "loads")
                elif opened and not target and not test:
                    self.outside(nodes, edges, place.owner(path, line), name)
            for line, scheme, host, port in services if not test else ():
                self.service(nodes, edges, place.owner(path, line), scheme, host, port)
        for path, used in place.each(place.code, clients):
            if TEST.search(path):
                continue
            for kind, title in used:
                node = self.known(nodes, kind, title)
                callers = [
                    n["id"]
                    for n in place.functions.get(path, [])
                    if any(
                        t == title and r.match(d)
                        for d in n["dependencies"]
                        for r, _, t in CLIENTS
                    )
                ]
                for who in callers or [path]:
                    edges[who, node] = "uses"

        # The engine itself opens these, so they count as used.
        for path in files:
            if path in ("project.godot", "ProjectSettings/EditorBuildSettings.asset"):
                file(path)
        done = set()
        while todo and len(nodes) < MOST:
            path = todo.pop()
            if path in done or not path.endswith(
                (
                    ".tscn",
                    ".tres",
                    ".godot",
                    ".unity",
                    ".prefab",
                    ".mat",
                    ".asset",
                    ".gltf",
                    ".controller",
                    ".html",
                    ".htm",
                    ".css",
                    ".scss",
                )
            ):
                continue
            done.add(path)
            for _, names in place.each([path], references):
                for name in names:
                    target = find(name.split("::")[0], path)
                    if target and target != path:
                        edges[f"@file/{path}", end(target)] = (
                            "contains" if target in place.code else "loads"
                        )
        hosts = [n for n in nodes.values() if n["kind"] == "external"]
        if len(hosts) > 6:
            for n in hosts:
                n["parent"] = "@hosts"
            nodes["@hosts"] = {
                "id": "@hosts",
                "kind": "files",
                "name": "Outside services",
                "side": True,
            }
        return list(nodes.values()), [[a, b, what] for (a, b), what in edges.items()]

    def identities(self, place, known):
        """Godot uids and Unity guids, by the file they stand for."""
        found = {}
        marks = [
            p
            for p in place.files
            if p.endswith((".uid", ".meta", ".import", ".tscn", ".tres"))
        ][:20000]
        for path, uid in place.each(marks, identity):
            target = path
            for ending in (".uid", ".meta", ".import"):
                target = target.removesuffix(ending)
            if uid and target in known:
                found[uid[0]] = target
        return found

    def outside(self, nodes, edges, who, name):
        """A data or config file that is not in the project folder, such as a database made at run time."""
        leaf = name.rsplit("/", 1)[-1]
        ext = leaf.rsplit(".", 1)[-1].lower()
        if KIND[ext] not in ("data", "config") or not re.fullmatch(
            r"[\w.-]*\w\.\w+", leaf
        ):
            return
        nodes.setdefault(
            "@files",
            {
                "id": "@files",
                "kind": "files",
                "name": "Files outside the project",
                "side": True,
            },
        )
        node = f"@files/{leaf}"
        nodes[node] = {
            "id": node,
            "kind": KIND[ext],
            "name": leaf,
            "parent": "@files",
            "caption": "Not in this folder",
            "facts": [["Name in the code", name]],
        }
        edges[who, node] = "opens"

    def known(self, nodes, kind, title):
        node = f"@{'db' if kind == 'database' else 'host'}/{title}"
        nodes.setdefault(
            node,
            {
                "id": node,
                "kind": kind,
                "name": title,
                "side": True,
                "caption": "Database" if kind == "database" else "Outside service",
            },
        )
        return node

    def service(self, nodes, edges, who, scheme, host, port):
        if scheme in ENGINES:
            edges[who, self.known(nodes, "database", ENGINES[scheme])] = "connects to"
            return
        host = host.lower().rstrip(".")
        near = host in LOCAL
        if (
            NOT_SERVICES.search(host)
            or (near and not port)
            or (not near and "." not in host and not port)
        ):
            return
        # Names without a dot are other containers, which have one address each.
        host = host + port if near or "." in host else host
        node = f"@host/{host}"
        nodes[node] = {
            "id": node,
            "kind": "external",
            "name": host,
            "side": True,
            "caption": "On this computer" if near else "Outside service",
        }
        edges[who, node] = "calls"


def on_the_map(kinds):
    """The file behind a node, when it is on the map and really inside the project."""
    project, node = request.args["project"], request.args["node"]
    if project not in projects():
        abort(404)
    known = {n["id"]: n for n in drawn(project)["nodes"] if n["layer"] == "resources"}
    found = known.get(node, {})
    if found.get("kind") not in kinds or not found.get("path"):
        abort(404)
    place = Place(project, projects()[project], {"nodes": [], "edges": []})
    path = place.root / found["path"]
    if (
        path.resolve() != path
        or not path.is_relative_to(place.root)
        or not path.is_file()
    ):
        abort(404)
    return place, path


@Resources.blueprint.get("/file")
def preview():
    """An image, sound, video or 3D model that is on the map, so its details can show it."""
    place, path = on_the_map(("image", "audio", "video", "model"))
    if beside := request.args.get("beside"):
        # A model can keep its shape and textures in other files, and may only ask for those it names.
        if beside not in references(
            path.name, place.text(str(path.relative_to(place.root)), 20e6)
        ):
            abort(404)
        path = path.parent / beside
        if (
            path.resolve() != path
            or not path.is_relative_to(place.root)
            or not path.is_file()
        ):
            abort(404)
    if path.stat().st_size > 60e6:
        abort(404)
    kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    # Players ask for parts of a file, to show its length and to jump in it.
    response = send_file(path, mimetype=kind, conditional=True)
    # An SVG can hold scripts. As an image it cannot run them, and the sandbox covers opening it directly.
    response.headers["Content-Security-Policy"] = (
        "sandbox; default-src 'none'; style-src 'unsafe-inline'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@Resources.blueprint.get("/text")
def contents():
    """What a config or data file holds, without the values of passwords and keys."""
    _, path = on_the_map(("config", "data", "page", "scene", "material"))
    ext = path.suffix[1:].lower()
    if head(path) == b"SQLite format 3\0":
        return jsonify(tables(path))
    with path.open("rb") as file:
        raw = file.read(LONGEST + 1)
    if b"\0" in raw[:4000]:
        return jsonify(
            text=None, reason="This is a binary file, so there is no text to show"
        )
    text = raw[:LONGEST].decode(errors="replace")
    if "PRIVATE KEY" in text:
        return jsonify(text=None, reason="Hidden, because it may contain a secret")
    text, hidden = PRIVATE.subn(r"\1••••\3", text)
    text, more = re.subn(r"://[^/@\s:]+:[^/@\s]+@", "://••••@", text)
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if SECRET.search(line) and "••••" not in line:
            lines[i], hidden = "••••", hidden + 1
    return jsonify(
        text="\n".join(lines),
        language=SPEAKS.get(ext),
        cut=len(raw) > LONGEST,
        hidden=hidden + more,
    )


def head(path):
    with path.open("rb") as file:
        return file.read(16)


def tables(path):
    """The tables of an SQLite file with their row counts. It is opened read-only."""
    try:
        with contextlib.closing(
            sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=2)
        ) as db:
            rows = db.execute(
                "select name,sql from sqlite_master where type='table' and name not like 'sqlite_%' order by name limit 60"
            ).fetchall()
            parts = []
            for name, sql in rows:
                quoted = '"' + name.replace('"', '""') + '"'
                count = db.execute(
                    f"select count(*) from (select 1 from {quoted} limit 100001)"
                ).fetchone()[0]
                many = (
                    "over 100,000 rows"
                    if count > 100_000
                    else f"{count:,} row{'' if count == 1 else 's'}"
                )
                parts.append(f"-- {many}\n{sql};")
    except sqlite3.Error as error:
        return {"text": None, "reason": f"This database could not be read ({error})"}
    return {"text": "\n\n".join(parts) or "-- No tables", "language": "sql"}


ADAPTER = Resources()
