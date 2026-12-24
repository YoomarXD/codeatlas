"""Draws the services of a compose file as boxes, with the code of each inside and its live status."""

import importlib.util
import posixpath
import re
import shutil
import subprocess
import time

from ..layers import Adapter
from ..store import projects

NAMES = [f"{n}.{e}" for n in ("compose", "docker-compose") for e in ("yaml", "yml")]
ENGINES = [
    ("PostgreSQL", r"postgres|postgis|timescale|pgvector"),
    ("MongoDB", r"\bmongo"),
    ("Redis", r"\b(redis|valkey|keydb)\b"),
    ("MySQL", r"\b(mysql|mariadb|percona)\b"),
    ("RabbitMQ", r"\brabbitmq\b"),
]
FORMAT = '{{.Label "com.docker.compose.service"}}\t{{.Label "com.docker.compose.project.working_dir"}}\t{{.Label "com.docker.compose.project.config_files"}}\t{{.Names}}\t{{.State}}\t{{.Status}}'


def rows(value):
    """Compose lets most settings be a list or a mapping."""
    if isinstance(value, dict):
        return [f"{k}={v}" for k, v in value.items()]
    return [str(v) for v in value or []]


def compose(root, files):
    """The main compose file: the one highest up. Override files next to it are merged in."""
    import yaml

    found = [p for p in files if p.rsplit("/", 1)[-1] in NAMES]
    if not found:
        return None, {}
    main = min(found, key=lambda p: (p.count("/"), NAMES.index(p.rsplit("/", 1)[-1])))
    services = {}
    for path in (main, re.sub(r"\.(ya?ml)$", r".override.\1", main)):
        if (root / path).is_file():
            data = yaml.safe_load((root / path).read_text()) or {}
            for name, service in (data.get("services") or {}).items():
                services[name] = services.get(name, {}) | (service or {})
    return main, services


class Docker(Adapter):
    name = "docker"
    title = "Docker"
    about = "Each service of the compose file as a box around its code, with links and live status"
    files = (*NAMES, "*.override.yml", "*.override.yaml")

    def __init__(self):
        self.seen = (0, [])

    def problem(self):
        return (
            ""
            if importlib.util.find_spec("yaml")
            else "Needs PyYAML: pip install PyYAML"
        )

    def map(self, place):
        main, services = compose(place.root, place.files)
        if not services:
            return [], []
        base = posixpath.dirname(main)
        nodes, edges, taken = {}, {}, {}

        def inside(path):
            """A folder of this project, or None when it lies elsewhere."""
            path = re.sub(r"\$\{\w+:?-([^}]*)\}", r"\1", str(path))
            if path.startswith(("/", "~", "$")) or "://" in path:
                return None
            path = posixpath.normpath(posixpath.join(base, path))
            return None if path.startswith("..") else "" if path == "." else path

        engines = {}
        for name, s in services.items():
            build = s.get("build")
            build = {"context": build} if isinstance(build, str) else build or {}
            image = str(s.get("image") or "")
            engine = next(
                (e for e, test in ENGINES if re.search(test, image or name)), None
            )
            box = f"@docker/{name}"
            aka = [f"@host/{h}" for h in {name, s.get("container_name")} if h]
            ports = [
                str(p.get("published", "")) if isinstance(p, dict) else str(p)
                for p in s.get("ports") or []
            ]
            for port in ports:
                m = re.search(r"(\d+):\d+(?:/\w+)?$", port)
                if m:
                    aka += [
                        f"@host/{h}:{m[1]}"
                        for h in ("127.0.0.1", "localhost", "0.0.0.0")
                    ]
            folder = None
            if build:
                folder = inside(build.get("context", "."))
                if folder == (base or "") and "/" in str(build.get("dockerfile", "")):
                    # One context for the whole repository. The Dockerfile's folder says which part is meant.
                    folder = inside(posixpath.dirname(build["dockerfile"]))
            sources = [
                str(v.get("source", ""))
                if isinstance(v, dict)
                else str(v).split(":")[0]
                for v in s.get("volumes") or []
            ]
            if folder is None and not build:
                mounts = [inside(v) for v in sources if v.startswith("./")]
                folder = next(
                    (
                        m
                        for m in mounts
                        if m and any(p.startswith(m + "/") for p in place.code)
                    ),
                    None,
                )
            shared = taken.get(folder) if folder is not None else None
            if folder is not None and not shared:
                taken[folder] = name
            facts = [
                ["Image", image.split("@")[0]]
                if image
                else ["Built from", folder or "The project folder"],
                *([["Same code as", shared]] if shared else []),
                *(
                    [
                        [
                            "Ports",
                            ", ".join(
                                re.sub(r"\$\{\w+:?-?([^}]*)\}", r"\1", p) for p in ports
                            ),
                        ]
                    ]
                    if ports
                    else []
                ),
                *([["Profile", ", ".join(s["profiles"])]] if s.get("profiles") else []),
                ["Compose file", main],
            ]
            nodes[box] = {
                "id": box,
                "kind": "database" if engine else "service",
                "shape": "cylinder" if engine else "box",
                "name": name,
                "holds": [folder] if folder is not None and not shared else [],
                "aka": aka,
                "facts": facts,
                "container": s.get("container_name"),
                "compose": str(place.root / main),
                "caption": "Not running",
            }
            if engine:
                engines.setdefault(engine, []).append(box)
        for engine, boxes in engines.items():
            if len(boxes) == 1:
                nodes[boxes[0]]["aka"].append(f"@db/{engine}")
        self.links(place, base, services, edges)
        return list(nodes.values()), [[a, b, what] for (a, b), what in edges.items()]

    def links(self, place, base, services, edges):
        names = {}
        for name, s in services.items():
            names |= {name: name} | (
                {s["container_name"]: name} if s.get("container_name") else {}
            )
        each = "|".join(map(re.escape, sorted(names, key=len, reverse=True)))
        address = re.compile(rf"(?://|@)({each})(?=[:/;\s\"']|$)")
        volumes = {}
        for name, s in services.items():
            box = f"@docker/{name}"

            def link(other, what, box=box):
                if names.get(other) and f"@docker/{names[other]}" != box:
                    edges.setdefault((box, f"@docker/{names[other]}"), what)

            for row in rows(s.get("environment")):
                key, _, value = row.partition("=")
                value = value.strip()
                for other in address.findall(value):
                    link(other, "talks to")
                # A database user can have the name of a service, so a bare word needs a telling key.
                if re.search(r"HOST|URL|ADDR|SERVER|ENDPOINT|BROKER", key):
                    link(value.split(":")[0], "talks to")
            for v in s.get("volumes") or []:
                source = (
                    str(v.get("source", ""))
                    if isinstance(v, dict)
                    else str(v).split(":")[0]
                )
                if (
                    source.startswith("./")
                    and source.endswith((".conf", ".template", ".cfg", ".yml", ".yaml"))
                    and source.rsplit("/", 1)[-1] not in NAMES
                ):
                    path = posixpath.normpath(posixpath.join(base, source))
                    for other in address.findall(place.text(path)):
                        link(other, "talks to")
                elif source and not source.startswith((".", "/", "$", "~")):
                    volumes.setdefault(source, []).append(name)
            mode = str(s.get("network_mode") or "")
            if mode.startswith("service:"):
                link(mode[8:], "shares the network of")
            needs = s.get("depends_on") or []
            for other in needs:
                link(other, "depends on")
        for volume, users in volumes.items():
            for other in users[1:]:
                pair = (f"@docker/{users[0]}", f"@docker/{other}")
                if pair not in edges and pair[::-1] not in edges:
                    edges[pair[::-1]] = f"shares {volume} with"

    def containers(self):
        """All containers, asked at most every 5 seconds however many windows are open."""
        at, found = self.seen
        if time.monotonic() - at > 5 or not at:
            done = subprocess.run(
                ["docker", "ps", "-a", "--no-trunc", "--format", FORMAT],
                capture_output=True,
                text=True,
                check=False,
                timeout=8,
            )
            found = None
            if not done.returncode:
                found = [r.split("\t") for r in done.stdout.splitlines()]
            self.seen = (time.monotonic(), found)
        return found

    def live(self, project, nodes):
        found = self.containers() if shutil.which("docker") else None
        if found is None:
            return {
                n["id"]: {"tone": "off", "text": "Docker not reachable"} for n in nodes
            }
        root, result = str(projects()[project]), {}
        for n in nodes:
            name = n["id"].removeprefix("@docker/")
            mine = [
                r
                for r in found
                if (
                    r[0] == name
                    and (n["compose"] in r[2].split(",") or (not r[2] and r[1] == root))
                )
                or (n["container"] and r[3] == n["container"])
            ]
            result[n["id"]] = summary([(r[4], r[5]) for r in mine])
        return result


def summary(states):
    """One status for all containers of a service. The worst one decides."""
    if not states:
        return {"tone": "off", "text": "Not running"}

    def judge(state, status):
        if state == "running":
            if "unhealthy" in status:
                return 0, "bad", "Unhealthy"
            if "starting" in status:
                return 2, "warn", "Starting"
            since = re.sub(r"^Up |\s*\(.*\)$|About |Less than ", "", status)
            return 4, "ok", "Up " + since
        if state == "restarting":
            return 1, "bad", "Restarting"
        if state == "exited":
            clean = "(0)" in status
            return 3, "off" if clean else "bad", "Stopped" if clean else "Crashed"
        return 3, "off", state.capitalize()

    _, tone, text = min(judge(*s) for s in states)
    return {
        "tone": tone,
        "text": f"{text}, {len(states)}×" if len(states) > 1 else text,
    }


ADAPTER = Docker()
