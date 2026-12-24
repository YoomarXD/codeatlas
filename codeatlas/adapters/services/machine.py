"""What this computer is running right now. Reads /proc and asks systemd, and never changes anything."""

import contextlib
import ipaddress
import os
import re
import shlex
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

PROC = Path("/proc")
LISTEN, OPEN, DIALING = "0A", "01", "02"
UNIT = (
    "Id,Description,ExecStart,MainPID,ActiveState,UnitFileState,WorkingDirectory,"
    "Listen,Triggers,Unit,TimersCalendar,TimersMonotonic"
)
SLOW = 60  # systemd, cron and Docker rarely change, so they are asked once a minute.


def address(text):
    """An address as the kernel writes it, such as 0100007F:1F90."""
    host, port = text.split(":")
    raw = bytes.fromhex(host)
    at = ipaddress.ip_address(
        b"".join(raw[i : i + 4][::-1] for i in range(0, len(raw), 4))
    )
    return str(getattr(at, "ipv4_mapped", None) or at), int(port, 16)


def ask(*command):
    """What a command prints, or nothing when it is missing, slow or not allowed."""
    if not shutil.which(command[0]):
        return ""
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=8
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout


def blocks(text):
    """The answer of systemctl show: one dict for each unit. A repeated key keeps all its lines."""
    for part in text.split("\n\n"):
        found = {}
        for line in part.splitlines():
            key, _, value = line.partition("=")
            found[key] = f"{found[key]}\n{value}" if key in found else value
        if found.get("Id"):
            yield found


def command(text):
    """The command line in ExecStart={ path=... ; argv[]=... ; ignore_errors=no ; ... }."""
    found = re.search(r"argv\[\]=(.*?) ; ignore_errors=", text or "", re.DOTALL)
    return split(found[1]) if found else []


def split(text):
    try:
        return shlex.split(text)
    except ValueError:
        return text.split()


def cron_jobs(text, source, users):
    """Lines of a crontab. System files have a user before the command, and your own does not."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or re.match(r"\w+\s*=", line):
            continue
        fields = 1 if line.startswith("@") else 5
        parts = line.split(None, fields + users)
        if len(parts) > fields + users:
            when = " ".join(parts[:fields])
            yield SimpleNamespace(when=when, args=split(parts[-1]), source=source)


class Machine:
    def __init__(self):
        self.known = {}  # Processes that were read before, since their command line stays the same
        self.slowly = (0, None)

    def look(self):
        """Processes, open ports, connections, units, scheduled jobs and containers."""
        processes = self.processes()
        listeners, links, sockets = self.network(processes)
        units, jobs, containers = self.boot()
        return SimpleNamespace(
            processes=processes,
            listeners=listeners,
            links=links,
            sockets=sockets,
            units=units,
            jobs=jobs,
            containers=containers,
            booted=time.time() - float((PROC / "uptime").read_text().split()[0]),
            ephemeral=int(
                (PROC / "sys/net/ipv4/ip_local_port_range").read_text().split()[0]
            ),
        )

    def processes(self):
        ticks = os.sysconf("SC_CLK_TCK")
        booted = time.time() - float((PROC / "uptime").read_text().split()[0])
        found = {}
        for entry in os.scandir(PROC):
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            with contextlib.suppress(OSError, ValueError, IndexError):
                stat = Path(entry.path, "stat").read_text()
                # The name in parentheses can hold anything, so count from the last one.
                name = stat[stat.index("(") + 1 : stat.rindex(")")]
                rest = stat[stat.rindex(")") + 2 :].split()
                before = self.known.get(pid)
                if before and before.ticks == rest[19] and before.name == name:
                    before.parent = int(rest[1])
                    found[pid] = before
                    continue
                args = Path(entry.path, "cmdline").read_bytes().decode(errors="replace")
                if not args:
                    continue  # A kernel thread
                group = Path(entry.path, "cgroup").read_text().strip()
                cwd = ""
                with contextlib.suppress(OSError):
                    cwd = os.readlink(entry.path + "/cwd")
                found[pid] = SimpleNamespace(
                    pid=pid,
                    parent=int(rest[1]),
                    name=name,
                    args=[a for a in args.split("\0") if a],
                    uid=entry.stat().st_uid,
                    unit=group.rsplit("/", 1)[-1],
                    cwd=cwd,
                    since=booted + int(rest[19]) / ticks,
                    ticks=rest[19],
                )
        self.known = found
        return found

    def network(self, processes):
        owners = {}
        for pid in processes:
            # Other users' processes keep theirs private. Then the port or unit has to tell.
            with contextlib.suppress(OSError):
                for entry in os.scandir(PROC / str(pid) / "fd"):
                    with contextlib.suppress(OSError):
                        target = os.readlink(entry.path)
                        if target.startswith("socket:["):
                            owners.setdefault(target[8:-1], pid)
        listeners, open_, here = [], [], {"127.0.0.1", "::1"}
        for kind in ("tcp", "tcp6", "udp", "udp6"):
            try:
                rows = (PROC / "net" / kind).read_text().splitlines()[1:]
            except OSError:
                continue
            for row in rows:
                parts = row.split()
                host, port = address(parts[1])
                here.add(host)
                stream = kind.startswith("tcp")
                if parts[3] == LISTEN if stream else parts[2].endswith(":0000"):
                    listeners.append(
                        SimpleNamespace(
                            port=port,
                            udp=not stream,
                            uid=int(parts[7]),
                            pid=owners.get(parts[9]),
                        )
                    )
                elif stream and parts[3] in (OPEN, DIALING) and parts[9] in owners:
                    open_.append((owners[parts[9]], port, *address(parts[2])))
        serving = {n.port for n in listeners if not n.udp}
        links = {
            (pid, "" if host in here or host.startswith("127.") else host, port)
            for pid, mine, host, port in open_
            if mine not in serving
        }
        sockets = {}
        with contextlib.suppress(OSError):
            for row in (PROC / "net/unix").read_text().splitlines()[1:]:
                parts = row.split()
                # The flag marks a socket that accepts connections.
                if len(parts) == 8 and parts[3] == "00010000" and parts[7][0] == "/":
                    sockets[parts[7]] = owners.get(parts[6])
        return listeners, links, sockets

    def boot(self):
        at, found = self.slowly
        if found and time.monotonic() - at < SLOW:
            return found
        units, jobs = {}, []
        for scope in ("system", "user"):
            text = ask(
                "systemctl", f"--{scope}", "show", "*.service", "*.timer", "*.socket", "-p", UNIT
            )  # fmt: skip
            for row in blocks(text):
                units.setdefault(
                    row["Id"],
                    SimpleNamespace(
                        id=row["Id"],
                        scope=scope,
                        about=row.get("Description", ""),
                        args=command(row.get("ExecStart")),
                        main=int(row.get("MainPID") or 0),
                        state=row.get("ActiveState", ""),
                        boot=row.get("UnitFileState", "").startswith("enabled"),
                        cwd=row.get("WorkingDirectory", "").lstrip("!-"),
                        listen=re.findall(
                            r"(\S+) \((?:Stream|Datagram)\)", row.get("Listen", "")
                        ),
                        starts=(row.get("Triggers") or row.get("Unit") or "").split(),
                        when=re.findall(
                            r"On(\w+=.*?) ; next_elapse",
                            row.get("TimersCalendar", "")
                            + row.get("TimersMonotonic", ""),
                        ),
                    ),
                )
        for path in [Path("/etc/crontab"), *sorted(Path("/etc/cron.d").glob("*"))]:
            with contextlib.suppress(OSError):
                jobs += cron_jobs(path.read_text(), str(path), 1)
        jobs += cron_jobs(ask("crontab", "-l"), "Your crontab", 0)
        for every in ("hourly", "daily", "weekly", "monthly"):
            for path in sorted(Path(f"/etc/cron.{every}").glob("[!.]*")):
                jobs.append(
                    SimpleNamespace(
                        when="@" + every, args=[str(path)], source=str(path.parent)
                    )
                )
        containers = {}
        for row in ask(
            "docker", "ps", "--format", "{{.Names}}\t{{.Image}}\t{{.Ports}}"
        ).splitlines():
            name, image, ports = (row.split("\t") + ["", ""])[:3]
            for low, high in re.findall(r":(\d+)(?:-(\d+))?->", ports):
                for port in range(int(low), int(high or low) + 1):
                    containers[port] = (name, image)
        self.slowly = (time.monotonic(), (units, jobs, containers))
        return self.slowly[1]
