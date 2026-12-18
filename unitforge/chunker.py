"""AST chunking: Python with the stdlib `ast`, Java with tree-sitter.

Every chunk is one function, method or class, with its parameters, return type and the names it
calls. The call names feed the call-graph half of retrieval (see store.Retriever).
"""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from pathlib import Path

SKIP_DIRS = {
    ".git",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "build",
    "target",
    "out",
    "dist",
    ".tox",
    ".mypy_cache",
    "uf_tests",
    "uf_java_tests",
    "uf_java_out",
}


@dataclass
class Chunk:
    id: str
    path: str  # repo-relative, forward slashes
    lang: str  # python | java
    kind: str  # function | method | class | constructor
    name: str
    qualname: str
    start: int
    end: int
    code: str
    params: list[dict] = field(default_factory=list)  # [{"name", "type", "default"}]
    owner: str | None = None  # enclosing class
    is_static: bool = False
    returns: str | None = None
    calls: list[str] = field(default_factory=list)  # names of functions/methods this chunk calls
    package: str | None = None  # Java package

    def to_dict(self) -> dict:
        return asdict(self)


# ----------------------------------------------------------------------------- python
def _py_params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[dict]:
    args = fn.args.posonlyargs + fn.args.args
    defaults: list[ast.expr | None] = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
    out = []
    for a, d in zip(args, defaults):
        if a.arg in ("self", "cls"):
            continue
        out.append(
            {
                "name": a.arg,
                "type": ast.unparse(a.annotation) if a.annotation else None,
                "default": ast.unparse(d) if d is not None else None,
            }
        )
    return out


def _py_calls(node: ast.AST) -> list[str]:
    names = []
    for n in ast.walk(node):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                names.append(f.id)
            elif isinstance(f, ast.Attribute):
                names.append(f.attr)
    return sorted(set(names))


def chunk_python(path: str, src: str) -> list[Chunk]:
    tree = ast.parse(src)
    lines = src.splitlines()
    chunks: list[Chunk] = []

    def seg(node: ast.stmt) -> str:
        return "\n".join(lines[node.lineno - 1 : node.end_lineno])

    def fn_chunk(node: ast.FunctionDef | ast.AsyncFunctionDef, owner: str | None) -> Chunk:
        q = f"{owner}.{node.name}" if owner else node.name
        static = any(isinstance(d, ast.Name) and d.id in ("staticmethod", "classmethod") for d in node.decorator_list)
        kind = "function" if owner is None else ("constructor" if node.name == "__init__" else "method")
        return Chunk(
            f"{path}::{q}",
            path,
            "python",
            kind,
            node.name,
            q,
            node.lineno,
            node.end_lineno or node.lineno,
            seg(node),
            _py_params(node),
            owner=owner,
            is_static=static,
            returns=ast.unparse(node.returns) if node.returns else None,
            calls=_py_calls(node),
        )

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            chunks.append(fn_chunk(node, None))
        elif isinstance(node, ast.ClassDef):
            chunks.append(
                Chunk(
                    f"{path}::{node.name}",
                    path,
                    "python",
                    "class",
                    node.name,
                    node.name,
                    node.lineno,
                    node.end_lineno or node.lineno,
                    seg(node),
                )
            )
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    chunks.append(fn_chunk(sub, node.name))
    return chunks


# ----------------------------------------------------------------------------- java
@lru_cache(maxsize=1)
def _java_parser():
    import tree_sitter_java
    from tree_sitter import Language, Parser

    return Parser(Language(tree_sitter_java.language()))


def _text(node, src: bytes) -> str:
    return src[node.start_byte : node.end_byte].decode("utf-8", errors="replace")


def _java_calls(node, src: bytes) -> list[str]:
    names, stack = set(), [node]
    while stack:
        n = stack.pop()
        if n.type == "method_invocation":
            nm = n.child_by_field_name("name")
            if nm is not None:
                names.add(_text(nm, src))
        stack.extend(n.children)
    return sorted(names)


def chunk_java(path: str, text: str) -> list[Chunk]:
    src = text.encode("utf-8")
    root = _java_parser().parse(src).root_node
    package = None
    chunks: list[Chunk] = []
    for child in root.children:
        if child.type == "package_declaration":
            package = _text(child, src).replace("package", "").strip(" ;\n")

    def visit_class(cls, outer: str | None) -> None:
        name_node = cls.child_by_field_name("name")
        cname = _text(name_node, src) if name_node else Path(path).stem
        owner = f"{outer}.{cname}" if outer else cname
        body = cls.child_by_field_name("body")
        if body is None:
            return
        for m in body.children:
            if m.type in ("class_declaration", "record_declaration", "enum_declaration"):
                visit_class(m, owner)
            if m.type not in ("method_declaration", "constructor_declaration"):
                continue
            mods = next((_text(c, src) for c in m.children if c.type == "modifiers"), "")
            if "private" in mods.split():
                continue
            mname = _text(m.child_by_field_name("name"), src)
            params = []
            plist = m.child_by_field_name("parameters")
            for p in plist.children if plist else []:
                if p.type in ("formal_parameter", "spread_parameter"):
                    t, n = p.child_by_field_name("type"), p.child_by_field_name("name")
                    if t is not None and n is not None:
                        params.append({"name": _text(n, src), "type": _text(t, src), "default": None})
            rtype = m.child_by_field_name("type")
            kind = "constructor" if m.type == "constructor_declaration" else "method"
            chunks.append(
                Chunk(
                    f"{path}::{owner}.{mname}",
                    path,
                    "java",
                    kind,
                    mname,
                    f"{owner}.{mname}",
                    m.start_point[0] + 1,
                    m.end_point[0] + 1,
                    _text(m, src),
                    params,
                    owner=owner,
                    is_static="static" in mods.split(),
                    returns=_text(rtype, src) if rtype else None,
                    calls=_java_calls(m, src),
                    package=package,
                )
            )

    stack = list(root.children)
    while stack:
        n = stack.pop(0)
        if n.type in ("class_declaration", "record_declaration", "enum_declaration"):
            visit_class(n, None)
    return chunks


# ----------------------------------------------------------------------------- repo
def chunk_file(root: Path, file: Path) -> list[Chunk]:
    rel = file.relative_to(root).as_posix()
    try:
        src = file.read_text(encoding="utf-8", errors="replace")
        if file.suffix == ".py":
            return chunk_python(rel, src)
        if file.suffix == ".java":
            return chunk_java(rel, src)
    except (SyntaxError, ValueError, RecursionError):
        return []
    return []


def iter_source_files(root: Path, suffixes: tuple[str, ...] = (".py", ".java")):
    for f in sorted(root.rglob("*")):
        if f.suffix in suffixes and f.is_file() and not (set(f.relative_to(root).parts) & SKIP_DIRS):
            yield f


def chunk_repo(root: str | Path) -> list[Chunk]:
    root = Path(root)
    out: list[Chunk] = []
    for f in iter_source_files(root):
        out.extend(chunk_file(root, f))
    return out
