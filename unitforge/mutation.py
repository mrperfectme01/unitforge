"""Mutation testing for the changed lines (Python via `ast`, Java via tree-sitter).

Each mutant makes one small change on an added line: an arithmetic / comparison / boolean operator
swap, a negated or boundary-shifted condition, a shifted numeric constant, a flipped boolean, a
removed `not`, or a `return` replaced with `return None`. A mutant is killed when a test run fails
against it.

We score two suites on the same mutants:
  before = the repo's existing tests,  after = existing + generated tests.
Mutants on lines no test executes are counted as survivors without running (as PIT does), and
mutants that do not compile are dropped from the total. Workers run in separate repo copies.
"""

from __future__ import annotations

import ast
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from itertools import zip_longest
from pathlib import Path

from . import sandbox
from .config import settings

BOUNDARY = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt}
NEGATE = {
    ast.Lt: ast.GtE,
    ast.LtE: ast.Gt,
    ast.Gt: ast.LtE,
    ast.GtE: ast.Lt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
ARITH = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Mult,
    ast.Mod: ast.FloorDiv,
    ast.Pow: ast.Mult,
    ast.And: ast.Or,
    ast.Or: ast.And,
}
JAVA_SWAP = {
    "+": "-",
    "-": "+",
    "*": "/",
    "/": "*",
    "%": "*",
    "<": "<=",
    "<=": "<",
    ">": ">=",
    ">=": ">",
    "==": "!=",
    "!=": "==",
    "&&": "||",
    "||": "&&",
}


@dataclass
class Mutant:
    path: str
    line: int
    desc: str
    source: str  # full mutated file


# ----------------------------------------------------------------------------- python
def _py_sites(tree: ast.AST, lines: set[int]) -> list[tuple[ast.AST, str]]:
    sites: list[tuple[ast.AST, str]] = []
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) not in lines:
            continue
        if isinstance(node, (ast.BinOp, ast.BoolOp, ast.AugAssign)) and type(node.op) in ARITH:
            sites.append((node, "arith"))
        elif isinstance(node, ast.Compare):
            op = type(node.ops[0])
            if op in BOUNDARY:
                sites.append((node, "boundary"))
            if op in NEGATE:
                sites.append((node, "negate"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            sites.append((node, "bool"))
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float):
            sites.append((node, "num"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.Not, ast.USub)):
            sites.append((node, "unary"))
        elif (
            isinstance(node, ast.Return)
            and node.value is not None
            and not (isinstance(node.value, ast.Constant) and node.value.value is None)
        ):
            sites.append((node, "return"))
    return sites


def _py_apply(node, kind: str) -> str:
    if kind == "arith":
        old = type(node.op)
        node.op = ARITH[old]()
        return f"{old.__name__} -> {type(node.op).__name__}"
    if kind in ("boundary", "negate"):
        old = type(node.ops[0])
        node.ops[0] = (BOUNDARY if kind == "boundary" else NEGATE)[old]()
        return f"{old.__name__} -> {type(node.ops[0]).__name__}"
    if kind == "bool":
        node.value = not node.value
        return f"{not node.value} -> {node.value}"
    if kind == "num":
        old = node.value
        node.value = old + 1
        return f"{old} -> {node.value}"
    if kind == "unary":
        if isinstance(node.op, ast.USub):
            node.op = ast.UAdd()
            return "-x -> +x"
        node.operand = ast.UnaryOp(op=ast.Not(), operand=node.operand)
        return "not x -> x"
    node.value = ast.Constant(value=None)
    return "return x -> return None"


def python_mutants(path: str, src: str, lines: set[int]) -> list[Mutant]:
    out = []
    try:
        n = len(_py_sites(ast.parse(src), lines))
    except SyntaxError:
        return []
    for i in range(n):
        tree = ast.parse(src)
        node, kind = _py_sites(tree, lines)[i]
        line = getattr(node, "lineno", 0)
        desc = _py_apply(node, kind)
        out.append(Mutant(path, line, desc, ast.unparse(ast.fix_missing_locations(tree))))
    return out


# ----------------------------------------------------------------------------- java
def java_mutants(path: str, src: str, lines: set[int]) -> list[Mutant]:
    from .chunker import _java_parser

    data = src.encode("utf-8")
    root = _java_parser().parse(data).root_node
    edits: list[tuple[int, int, str, int, str]] = []  # start, end, replacement, line, desc
    stack = [root]
    while stack:
        n = stack.pop()
        stack.extend(n.children)
        line = n.start_point[0] + 1
        if line not in lines:
            continue
        if n.type == "binary_expression":
            op = n.child_by_field_name("operator")
            if op is not None and op.type in JAVA_SWAP:
                edits.append(
                    (op.start_byte, op.end_byte, JAVA_SWAP[op.type], line, f"{op.type} -> {JAVA_SWAP[op.type]}")
                )
        elif n.type in ("true", "false"):
            new = "false" if n.type == "true" else "true"
            edits.append((n.start_byte, n.end_byte, new, line, f"{n.type} -> {new}"))
        elif n.type == "decimal_integer_literal":
            txt = data[n.start_byte : n.end_byte].decode().rstrip("lL")
            if txt.isdigit():
                edits.append((n.start_byte, n.end_byte, str(int(txt) + 1), line, f"{txt} -> {int(txt) + 1}"))
        elif n.type == "unary_expression" and n.children and n.children[0].type == "!":
            edits.append((n.children[0].start_byte, n.children[0].end_byte, "", line, "!x -> x"))
    out = []
    for s, e, rep, line, desc in sorted(edits):
        out.append(Mutant(path, line, desc, (data[:s] + rep.encode() + data[e:]).decode("utf-8")))
    return out


# ----------------------------------------------------------------------------- runner
def _worker_copy(workdir: Path) -> Path:
    dst = Path(tempfile.mkdtemp(prefix="uf_mut_")) / "repo"
    shutil.copytree(
        workdir,
        dst,
        ignore=shutil.ignore_patterns(
            ".git",
            sandbox.VENV_DIR,  # shared: workers use the main copy's interpreter
            "uf_java_out",
            "uf_probe",
            "uf_java_reports",
            ".ufcov",
            "cov.json",
            "jacoco.*",
            "__pycache__",
        ),
    )
    return dst


def existing_tests_for(
    m: Mutant, all_existing: list[str], line_tests: dict[str, dict[int, list[str]]] | None
) -> list[str]:
    """The existing test files worth running against a mutant.

    With per-test coverage (coverage.py contexts from the baseline run) that is exactly the files whose
    tests executed the mutated line, as PIT and mutmut do. Lines run only at import time, or a baseline
    without contexts, fall back to the whole existing suite.
    """
    if line_tests is None or m.path not in line_tests:
        return all_existing
    files = line_tests[m.path].get(m.line, [])
    if sandbox.IMPORT_TIME in files:
        return all_existing
    return [f for f in files if not f.startswith(sandbox.GENERATED_PY_DIR)]


def _run_mutant(
    m: Mutant, wd: Path, existing_py: list[str], java_classes: dict[str, list[str]], python: str = sys.executable
) -> dict:
    f = wd / m.path
    original = f.read_text(encoding="utf-8")
    f.write_text(m.source, encoding="utf-8")
    try:
        if m.path.endswith(".py"):
            pytest = [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-o", "addopts="]
            rc_gen = (
                sandbox.run_cmd([*pytest, sandbox.GENERATED_PY_DIR], wd).returncode
                if (wd / sandbox.GENERATED_PY_DIR).exists()
                else 0
            )
            rc_ex = sandbox.run_cmd(pytest + existing_py, wd).returncode if existing_py else 0
            return {"status": "ok", "gen": rc_gen != 0, "existing": rc_ex != 0, "timeout": 124 in (rc_gen, rc_ex)}
        comp = sandbox.compile_java(wd, "uf_java_out", sandbox.java_sources(wd))
        if comp.returncode != 0:
            return {"status": "stillborn"}

        def junit(classes: list[str]) -> int:
            if not classes:
                return 0
            r = sandbox.run_cmd(
                [
                    "java",
                    "-jar",
                    ".uf_tools/junit.jar",
                    "execute",
                    "-cp",
                    "uf_java_out",
                    "--disable-banner",
                    "--details=none",
                    *[f"--select-class={c}" for c in classes],
                ],
                wd,
            )
            return r.returncode

        rc_gen, rc_ex = junit(java_classes["generated"]), junit(java_classes["existing"])
        return {"status": "ok", "gen": rc_gen != 0, "existing": rc_ex != 0, "timeout": 124 in (rc_gen, rc_ex)}
    finally:
        f.write_text(original, encoding="utf-8")


def run(
    workdir: Path,
    changed: dict[str, set[int]],
    covered: dict[str, set[int]] | None = None,
    max_mutants: int | None = None,
    line_tests: dict[str, dict[int, list[str]]] | None = None,
) -> dict:
    """Mutate the changed lines and run the tests against each mutant.

    `line_tests` is the baseline's per-line map of existing tests (see `sandbox.run_python`); without it
    every mutant runs the whole existing suite.
    """
    s = settings()
    cap = max_mutants or s.max_mutants
    per_file: list[list[Mutant]] = []
    for path, lines in sorted(changed.items()):
        src = (workdir / path).read_text(encoding="utf-8", errors="replace")
        per_file.append(python_mutants(path, src, lines) if path.endswith(".py") else java_mutants(path, src, lines))
    # round-robin across files so the budget is not spent on the first file alone
    mutants = [m for group in zip_longest(*per_file) for m in group if m is not None][:cap]
    if not mutants:
        return {
            "total": 0,
            "killed": 0,
            "score": None,
            "score_before": None,
            "killed_before": 0,
            "survivors": [],
            "stillborn": 0,
            "timed_out": 0,
            "by_lang": {},
        }

    all_existing = sandbox.existing_python_tests(workdir) if any(p.endswith(".py") for p in changed) else []
    java_classes: dict[str, list[str]] = {"generated": [], "existing": []}
    if any(p.endswith(".java") for p in changed) and sandbox.ensure_java_tools(workdir):
        for src_path in sandbox.java_sources(workdir):
            text = (workdir / src_path).read_text(encoding="utf-8", errors="replace")
            if sandbox._is_test_class(text):
                key = "generated" if src_path.startswith(sandbox.GENERATED_JAVA_DIR) else "existing"
                java_classes[key].append(sandbox._class_name(src_path, text))

    results: list[tuple[Mutant, dict]] = []
    to_run = []
    for m in mutants:
        if covered is not None and m.line not in covered.get(m.path, set()):
            results.append((m, {"status": "no_coverage", "gen": False, "existing": False}))
        else:
            to_run.append(m)
    python = sandbox.python_exe(workdir)
    workers = max(1, min(s.workers, len(to_run)))
    copies = [_worker_copy(workdir) for _ in range(workers)]
    chunks = [to_run[i::workers] for i in range(workers)]
    with ThreadPoolExecutor(workers) as pool:
        for part in pool.map(
            lambda args: [
                (m, _run_mutant(m, args[1], existing_tests_for(m, all_existing, line_tests), java_classes, python))
                for m in args[0]
            ],
            zip(chunks, copies),
        ):
            results += part
    for c in copies:
        shutil.rmtree(c.parent, ignore_errors=True)

    live = [(m, r) for m, r in results if r["status"] != "stillborn"]
    killed = [m for m, r in live if r["gen"] or r["existing"]]
    killed_before = [m for m, r in live if r["existing"]]
    by_lang: dict[str, dict] = {}
    for m, r in live:
        lang = "python" if m.path.endswith(".py") else "java"
        d = by_lang.setdefault(lang, {"total": 0, "killed": 0})
        d["total"] += 1
        d["killed"] += bool(r["gen"] or r["existing"])
    for d in by_lang.values():
        d["score"] = round(d["killed"] / d["total"], 3)
    total = len(live)
    return {
        "total": total,
        "killed": len(killed),
        "score": round(len(killed) / total, 3) if total else None,
        "killed_before": len(killed_before),
        "score_before": round(len(killed_before) / total, 3) if total else None,
        "stillborn": len(results) - total,
        "timed_out": sum(1 for _, r in live if r.get("timeout")),  # counted as killed, as PIT does
        "by_lang": by_lang,
        "survivors": sorted(
            f"{m.path}:{m.line} {m.desc}" + (" (no coverage)" if r["status"] == "no_coverage" else "")
            for m, r in live
            if not (r["gen"] or r["existing"])
        ),
    }
