"""Extract static facts without loading or executing project code."""

import ast
import hashlib
import importlib
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

LANG = {
    "py": "python",
    "js": "javascript",
    "mjs": "javascript",
    "cjs": "javascript",
    "jsx": "javascript",
    "ts": "typescript",
    "tsx": "tsx",
    "go": "go",
    "rs": "rust",
    "c": "c",
    "h": "cpp",
    "cpp": "cpp",
    "hpp": "cpp",
    "cc": "cpp",
    "sh": "bash",
    "bash": "bash",
    "lua": "lua",
    "cs": "c_sharp",
    "gd": "gdscript",
}
SECRET = re.compile(
    r"(?i)-----BEGIN [A-Z ]*PRIVATE KEY|\b(?:sk-|ghp_|AKIA|xoxb-)[\w-]{12,}|(?:token|password|secret|api[_-]?key)\s*[:=]\s*['\"][^'\"]{4,}"
)
DEFS = {
    "function_definition",
    "function_declaration",
    "method_declaration",
    "method_definition",
    "function_item",
    "generator_function_declaration",
    "arrow_function",
    "function_expression",
    "constructor_declaration",
    "constructor_definition",
    "local_function_statement",
}
SCOPES = {
    "class_declaration",
    "class_specifier",
    "class_definition",
    "impl_item",
    "struct_declaration",
    "record_declaration",
    "interface_declaration",
}
LOOPS = ("for_", "foreach_", "while_", "loop_", "do_statement")
CALLS = {
    "call_expression",
    "function_call",
    "command",
    "invocation_expression",
    "object_creation_expression",
    "call",
    "attribute_call",
}


def language(path):
    """Languages the parser does not know keep their file extension as a name."""
    ext = path.rsplit(".", 1)[-1]
    return LANG.get(ext, ext)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def facts(path, name, start, end, snippet, shape, calls, dependencies, depth, branch):
    recursive = name.split(".")[-1] in calls
    tech, cost = (
        ("Recursion", "Depends on recursion depth")
        if recursive
        else (
            ("Nested iteration", f"O(n^{depth})")
            if depth > 1
            else ("Iteration", "O(n)")
            if depth
            else ("Branching" if branch else "Sequential", "O(1)")
        )
    )
    return {
        "id": f"{path}:{name}",
        "path": path,
        "name": name,
        "line": start,
        "end": end,
        "version": digest(snippet),
        "shape": digest(shape),
        "calls": sorted(set(calls)),
        "dependencies": sorted(set(dependencies)),
        "depth": depth,
        "technique": tech,
        "complexity": cost,
        "secret": bool(SECRET.search(snippet)),
        "test": bool(re.search(r"(^|/)(tests?/|test_)|[._](test|spec)\.", path)),
    }


def python_defs(path, text):
    lines = text.splitlines()
    root = ast.parse(text)
    imports = {}
    for n in ast.walk(root):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for item in n.names:
                imports[item.asname or item.name.split(".")[0]] = (
                    getattr(n, "module", None) or item.name
                )

    def walk(n, scope):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            name = scope + n.name
            calls, deps, shape = [], set(), []
            depth = branch = 0

            def visit(x, level):
                nonlocal depth, branch
                if x is not n and isinstance(
                    x, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
                ):
                    return
                if isinstance(x, (ast.For, ast.AsyncFor, ast.While, ast.comprehension)):
                    level += 1
                    depth = max(depth, level)
                if isinstance(x, (ast.If, ast.IfExp, ast.Match)):
                    branch += 1
                if isinstance(x, ast.Name) and x.id in imports:
                    deps.add(imports[x.id])
                if isinstance(x, ast.Call):
                    if isinstance(x.func, ast.Name):
                        calls.append(x.func.id)
                    elif isinstance(x.func, ast.Attribute):
                        prefix = x.func.value
                        calls.append(
                            (prefix.id if isinstance(prefix, ast.Name) else "?")
                            + "."
                            + x.func.attr
                        )
                if isinstance(x, ast.Expr) and isinstance(x.value, ast.Constant):
                    return
                shape.append(type(x).__name__)
                for child in ast.iter_child_nodes(x):
                    visit(child, level)
                shape.append(")")

            visit(n, 0)
            start = min([n.lineno] + [d.lineno for d in n.decorator_list])
            yield facts(
                path,
                name,
                start,
                n.end_lineno,
                "\n".join(lines[start - 1 : n.end_lineno]),
                "".join(shape),
                calls,
                deps,
                depth,
                branch,
            )
        if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            scope += n.name + "."
        for child in ast.iter_child_nodes(n):
            yield from walk(child, scope)

    yield from walk(root, "")


@lru_cache
def parser(lang):
    from tree_sitter import Language, Parser

    mod = importlib.import_module(
        "tree_sitter_" + ("typescript" if lang == "tsx" else lang)
    )
    key = "language_" + lang if lang in ("tsx", "typescript") else "language"
    return Parser(Language(getattr(mod, key)()))


def called(node):
    """The name a call uses, such as "helper" or "self.save"."""
    if node.type in ("call", "attribute_call"):
        name = node.named_children[0].text.decode()
        before = node.prev_named_sibling if node.type == "attribute_call" else None
        if before is None:
            return name
        plain = before.type in ("identifier", "self")
        return (before.text.decode() if plain else "?") + "." + name
    target = next(
        filter(None, map(node.child_by_field_name, ("function", "name", "type"))), None
    )
    if not target:
        return None
    name = target.text.decode().replace("::", ".")
    if node.type in ("invocation_expression", "object_creation_expression"):
        name = re.sub(r"<.*>", "", name.replace("?.", "."), flags=re.DOTALL)
        name = re.sub(r"^(this|base)\.", "self.", name)
    return name


def parse(path, text):
    lang = LANG[Path(path).suffix[1:]]
    if lang == "python":
        return list(python_defs(path, text))
    root = parser(lang).parse(text.encode()).root_node
    if root.has_error and not root.named_child_count:
        raise SyntaxError(path)
    result = []
    stack = [(root, "")]
    while stack:
        n, scope = stack.pop()
        if n.type in SCOPES:
            label = n.child_by_field_name("name") or n.child_by_field_name("type")
            if label:
                scope += label.text.decode() + "."
        if n.type in DEFS:
            label = n.child_by_field_name("name") or n.child_by_field_name("declarator")
            if not label and n.parent:
                label = n.parent.child_by_field_name(
                    "name"
                ) or n.parent.child_by_field_name("key")
            while label and label.child_by_field_name("declarator"):
                label = label.child_by_field_name("declarator")
            if label or n.type == "constructor_definition":
                name = scope + (label.text.decode() if label else "_init")
                calls, shape, depth, branch = [], [], 0, 0
                todo = [(n, 0)]
                while todo:
                    child, level = todo.pop()
                    kind = child.type
                    if kind == "comment" or (child != n and kind in DEFS):
                        continue
                    if kind.startswith(LOOPS):
                        level += 1
                        depth = max(depth, level)
                    branch += kind.startswith("if_")
                    if kind in CALLS and (name_used := called(child)):
                        calls.append(name_used)
                    shape.append(kind)
                    todo.extend((c, level) for c in child.named_children)
                result.append(
                    facts(
                        path,
                        name,
                        n.start_point.row + 1,
                        n.end_point.row + 1,
                        n.text.decode(),
                        " ".join(shape),
                        calls,
                        [],
                        depth,
                        branch,
                    )
                )
                scope = name + "."
        stack.extend((c, scope) for c in reversed(n.named_children))
    return result


def connect(nodes):
    index = defaultdict(list)
    shapes = {n["id"]: n["shape"] for n in nodes}
    for n in nodes:
        index[n["name"].split(".")[-1]].append(n)
    edges = []
    for n in nodes:
        targets = set()
        unresolved = []
        spoken = language(n["path"])
        # A ready-made index has already worked out who calls whom.
        known = n.pop("targets", None)
        if known is not None:
            targets.update(t for t in known if t in shapes)
            unresolved = n.pop("unresolved")
        for call in n["calls"] if known is None else ():
            candidates = [
                c for c in index[call.split(".")[-1]] if language(c["path"]) == spoken
            ]
            if spoken == "python" and "." not in call:
                candidates = [
                    c
                    for c in candidates
                    if "." not in c["name"]
                    or n["name"].startswith(c["name"].rsplit(".", 1)[0])
                ]
            local = [c for c in candidates if c["path"] == n["path"]]
            if spoken in ("c_sharp", "gdscript") and "." not in call:
                # A bare call means the caller's own class first.
                own = n["name"].rpartition(".")[0]
                near = [c for c in local if c["name"].rpartition(".")[0] == own]
                local = near or local
            if call.startswith(("self.", "cls.")):
                local = [
                    c
                    for c in local
                    if c["name"].rpartition(".")[0] == n["name"].rpartition(".")[0]
                ]
                candidates = local
            elif "." in call:
                mod = call.split(".")[-2]
                candidates = [
                    c
                    for c in candidates
                    if Path(c["path"]).stem == mod or c["name"] == call
                ]
                local = []
            if len(local or candidates) == 1:
                targets.add((local or candidates)[0]["id"])
            else:
                unresolved.append(call)
        n["external"] = unresolved
        n["signature"] = digest(
            n["shape"] + repr(sorted(shapes[t] for t in targets)) + repr(unresolved)
        )
        edges.extend([n["id"], t] for t in sorted(targets))
    return edges
