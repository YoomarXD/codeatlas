"""Export a binary from a saved Ghidra project into CodeAtlas.

It works on a private copy, so a project that is open in Ghidra or in pyghidra-mcp is never touched.
"""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ... import store
from ...layers import tell
from . import folder, settings


def sizes(root):
    return {
        p: (p.stat().st_size, p.stat().st_mtime_ns)
        for p in root.rglob("*")
        if p.is_file()
    }


def copy(project, target):
    """Copy the saved project. If it is saved while copying, try again."""
    inner = project.with_suffix(".rep")
    for _ in range(3):
        before = sizes(inner)
        shutil.rmtree(target, ignore_errors=True)
        target.mkdir()
        shutil.copy2(project, target)
        shutil.copytree(inner, target / inner.name)
        if before == sizes(inner):
            return
    raise SystemExit("The project keeps changing. Try again when nobody is saving it")


def java(tool):
    """JAVA_HOME for Ghidra. It is often set only for the service or launcher that runs Ghidra."""
    if os.getenv("JAVA_HOME") or shutil.which("java"):
        return {}
    beside = Path(tool).resolve().parents[2].glob("jdk*/bin/java")
    found = sorted([*beside, *Path("/usr/lib/jvm").glob("*/bin/java")])
    if not found:
        raise SystemExit("Ghidra needs Java. Set JAVA_HOME to its folder")
    return {"JAVA_HOME": str(found[-1].parents[1])}


def main():
    cli = argparse.ArgumentParser(
        prog="python -m codeatlas.adapters.ghidra", description=__doc__
    )
    cli.add_argument("project", help="CodeAtlas project to show the binary in")
    cli.add_argument("file", type=Path, help="Ghidra project file, ending in .gpr")
    cli.add_argument(
        "--program", help="only this program, by its name in the Ghidra project"
    )
    cli.add_argument(
        "--mcp",
        help="address of a pyghidra-mcp server with this program, for live names",
    )
    args = cli.parse_args()
    if args.project not in store.projects():
        cli.error(f"CodeAtlas has no project called {args.project}")
    if args.file.suffix != ".gpr" or not args.file.is_file():
        cli.error("Give the .gpr file of a Ghidra project")
    tool = shutil.which("analyzeHeadless") or shutil.which(
        "analyzeHeadless",
        path=os.path.join(os.getenv("GHIDRA_INSTALL_DIR", ""), "support"),
    )
    if not tool:
        cli.error("analyzeHeadless is not on the PATH. Set GHIDRA_INSTALL_DIR")
    store.init()
    old = {p: p.stat().st_mtime_ns for p in folder().glob("*.json")}
    # Ghidra refuses paths with a hidden folder in them, and /tmp can be too small for gigabytes.
    with tempfile.TemporaryDirectory(prefix="ghidra-", dir="/var/tmp") as work:
        copy(args.file.resolve(), Path(work) / "copy")
        command = [tool, str(Path(work) / "copy"), args.file.stem, "-process"]
        command += [args.program] if args.program else []
        command += [
            "-recursive",
            "-readOnly",
            "-noanalysis",
            "-scriptPath",
            str(Path(__file__).parent),
        ]
        command += ["-postScript", "CodeAtlasExport.java", args.project]
        done = subprocess.run(
            command,
            env=os.environ | java(tool) | {"CODEATLAS_HOME": str(store.HOME)},
            capture_output=True,
            text=True,
            check=False,
        )
    made = [
        p
        for p in folder().glob("*.json")
        if p.name != "servers.json" and old.get(p) != p.stat().st_mtime_ns
    ]
    if not made:
        raise SystemExit(
            "Nothing was exported:\n" + (done.stdout + done.stderr)[-3000:]
        )
    for p in made:
        data = json.loads(p.read_text())
        # A fresh export has the current names, so earlier renames are already in it.
        p.with_suffix(".renames").unlink(missing_ok=True)
        if args.mcp:
            (folder() / "servers.json").write_text(
                json.dumps(settings() | {data["program"]: args.mcp})
            )
        print(
            f"{data['program']}: {len(data['functions']):,} functions, {len(data['calls']):,} calls"
        )
    tell([args.project])


if __name__ == "__main__":
    main()
