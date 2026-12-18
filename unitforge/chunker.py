"""AST-aware code chunking for Python (stdlib ast) and Java (brace-matched declarations)."""
from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass
from pathlib import Path

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "target", "out"}


@dataclass
class Chunk:
    id: str
    path: str          # repo-relative, forward slashes
    lang: str
    kind: str          # function | method | class
    name: str
    qualname: str
    start: int
    end: int
    code: str
    params: list[dict]  # [{"name":..., "type":..., "default":...}]
    owner: str | None = None   # enclosing class
    is_static: bool = False
    returns: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def _py_params(fn: ast.FunctionDef) -> list[dict]:
    args = fn.args.args
    defaults = [None] * (len(args) - len(fn.args.defaults)) + list(fn.args.defaults)
    out = []
    for a, d in zip(args, defaults):
        if a.arg in ("self", "cls"):
            continue
        out.append({
            "name": a.arg,
            "type": ast.unparse(a.annotation) if a.annotation else None,
            "default": ast.unparse(d) if d is not None else None,
        })
    return out


def chunk_python(path: str, src: str) -> list[Chunk]:
    tree = ast.parse(src)
    lines = src.splitlines()
    chunks: list[Chunk] = []

    def seg(node) -> str:
        return "\n".join(lines[node.lineno - 1: node.end_lineno])

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            chunks.append(Chunk(f"{path}::{node.name}", path, "python", "function", node.name,
                                node.name, node.lineno, node.end_lineno, seg(node), _py_params(node)))
        elif isinstance(node, ast.ClassDef):
            chunks.append(Chunk(f"{path}::{node.name}", path, "python", "class", node.name,
                                node.name, node.lineno, node.end_lineno, seg(node), []))
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    q = f"{node.name}.{sub.name}"
                    static = any(isinstance(d, ast.Name) and d.id == "staticmethod" for d in sub.decorator_list)
                    chunks.append(Chunk(f"{path}::{q}", path, "python", "method", sub.name, q,
                                        sub.lineno, sub.end_lineno, seg(sub), _py_params(sub),
                                        owner=node.name, is_static=static))
    return chunks


JAVA_CLASS_RE = re.compile(r"\b(class|interface|enum|record)\s+(\w+)")
JAVA_METHOD_RE = re.compile(
    r"^[ \t]*((?:public|protected|private|static|final|synchronized|abstract)\s+)*"
    r"([\w<>\[\],? ]+?)\s+(\w+)\s*\(([^)]*)\)\s*(?:throws [\w., ]+)?\s*\{",
    re.M,
)


def _match_brace(src: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(src) - 1


def chunk_java(path: str, src: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    cls = JAVA_CLASS_RE.search(src)
    owner = cls.group(2) if cls else Path(path).stem
    for m in JAVA_METHOD_RE.finditer(src):
        ret, name, params = m.group(2).strip(), m.group(3), m.group(4).strip()
        if ret in ("new", "return", "else") or name in ("if", "for", "while", "switch", "catch"):
            continue
        end = _match_brace(src, m.end() - 1)
        start_line = src.count("\n", 0, m.start()) + 1
        end_line = src.count("\n", 0, end) + 1
        plist = []
        for p in filter(None, (x.strip() for x in params.split(","))):
            parts = p.replace("final ", "").rsplit(" ", 1)
            if len(parts) == 2:
                plist.append({"name": parts[1], "type": parts[0], "default": None})
        mods = m.group(0)
        chunks.append(Chunk(f"{path}::{owner}.{name}", path, "java",
                            "method" if name != owner else "constructor", name, f"{owner}.{name}",
                            start_line, end_line, src[m.start(): end + 1], plist, owner=owner,
                            is_static=" static " in f" {mods} ", returns=ret))
    return [c for c in chunks if c.kind != "constructor"]


def chunk_file(root: Path, file: Path) -> list[Chunk]:
    rel = file.relative_to(root).as_posix()
    src = file.read_text(encoding="utf-8", errors="replace")
    try:
        if file.suffix == ".py":
            return chunk_python(rel, src)
        if file.suffix == ".java":
            return chunk_java(rel, src)
    except SyntaxError:
        return []
    return []


def chunk_repo(root: str | Path) -> list[Chunk]:
    root = Path(root)
    out: list[Chunk] = []
    for f in sorted(root.rglob("*")):
        if f.suffix in (".py", ".java") and not (set(f.relative_to(root).parts) & SKIP_DIRS):
            out.extend(chunk_file(root, f))
    return out
