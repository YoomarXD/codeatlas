"""Reads a project's CodeGraph index, so nothing it already parsed is parsed again.

CodeGraph (github.com/colbymchenry/codegraph) keeps functions and calls in .codegraph/codegraph.db.
A file whose text no longer matches the index goes to the core parser until the index catches up.
"""

import hashlib
import logging
import re
import sqlite3
from collections import defaultdict

from ..layers import Adapter
from ..structure import facts

logger = logging.getLogger(__name__)
KINDS = ("function", "method", "component")
CLASSES = ("namespace", "module", "package")
LOOP = re.compile(r"^\s*(?:\}\s*)?(?:async\s+)?(for|foreach|while|loop|do)\b")
BRANCH = re.compile(
    r"^\s*(?:\}\s*)?(if|elif|else if|switch|match|when)\b", re.MULTILINE
)


def loops(code):
    """How deep loops are nested, judged by indentation. The index does not say."""
    deepest, around = 0, []
    for line in code.splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        while around and around[-1] >= indent:
            around.pop()
        if LOOP.match(line):
            around.append(indent)
            deepest = max(deepest, len(around))
    return deepest


class Index:
    name = "codegraph"

    def __init__(self, file):
        self.file = file
        stat = file.stat()
        wal = file.with_name(file.name + "-wal")
        self.stamp = [stat.st_mtime_ns, wal.stat().st_size if wal.exists() else 0]
        db = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            self.hashes = dict(db.execute("select path,content_hash from files"))
            nodes = db.execute(
                """select id,kind,name,qualified_name,file_path,start_line,end_line,start_column,end_column
                from nodes where kind not in ('file','import','variable','constant') order by file_path,start_line"""
            ).fetchall()
            calls = db.execute(
                """select e.source,e.target,coalesce(json_extract(e.metadata,'$.refName'),t.name)
                from edges e join nodes t on t.id=e.target where e.kind in ('calls','instantiates')"""
            ).fetchall()
            missed = db.execute(
                "select from_node_id,reference_name from unresolved_refs where reference_kind in ('calls','instantiates')"
            ).fetchall()
            imports = db.execute(
                "select file_path,name from nodes where kind='import'"
            ).fetchall()
        finally:
            db.close()
        spaces = defaultdict(list)
        for _, kind, _, full, path, *_ in nodes:
            if kind in CLASSES:
                spaces[path].append(full + "::")
        self.ids, self.rows, self.heads = {}, defaultdict(list), defaultdict(list)
        for key, kind, _, full, path, *place in nodes:
            # A namespace says nothing the folder does not, so names match the core parser's.
            space = max(
                (s for s in spaces[path] if full.startswith(s)), key=len, default=""
            )
            name = full[len(space) :].replace("::", ".")
            self.ids[key] = f"{path}:{name}"
            if kind in KINDS:
                self.rows[path].append((key, name, *place))
        self.calls, self.missed = defaultdict(list), defaultdict(list)
        for a, b, name in calls:
            self.calls[a].append((b, name))
        for a, name in missed:
            self.missed[a].append(name)
        for path, name in imports:
            self.heads[path].append(name)
        self.suffixes = {p.rsplit(".", 1)[-1] for p in self.rows}

    def read(self, path, text):
        """The functions of a file, or None when the index does not cover this version of it."""
        if self.hashes.get(path) != hashlib.sha256(text.encode()).hexdigest():
            return None
        lines, found = text.splitlines(), []
        for key, name, start, end, left, right in self.rows.get(path, ()):
            if path.endswith(".py"):
                while start > 1 and lines[start - 2].lstrip().startswith("@"):
                    start -= 1
                code = "\n".join(lines[start - 1 : end])
            else:
                rows = lines[start - 1 : end]
                rows[-1] = rows[-1][:right]
                rows[0] = rows[0][left:]
                code = "\n".join(rows)
            calls = self.calls[key]
            missed = sorted({m.replace("::", ".") for m in self.missed[key]})
            names = [n.replace("::", ".") for _, n in calls] + missed
            roots = {n.split(".")[0] for n in names}
            node = facts(
                path,
                name,
                start,
                end,
                code,
                re.sub(r"\s+", " ", code),
                names,
                [i for i in self.heads[path] if re.split(r"[./]", i)[0] in roots],
                loops(code),
                len(BRANCH.findall(code)),
            )
            node["targets"] = sorted({self.ids[b] for b, _ in calls if b in self.ids})
            node["unresolved"] = missed
            node["text"] = code
            found.append(node)
        return found


class CodeGraph(Adapter):
    name = "codegraph"
    title = "CodeGraph"
    about = "Reads the index of the CodeGraph MCP when a project has one, so its code is not parsed twice"
    draws = False

    def reader(self, root):
        file = root / ".codegraph/codegraph.db"
        if not file.is_file():
            return None
        try:
            return Index(file)
        except sqlite3.Error:
            logger.exception("The CodeGraph index of %s could not be read", root)
            return None


ADAPTER = CodeGraph()
