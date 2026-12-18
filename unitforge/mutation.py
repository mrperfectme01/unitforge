"""Small AST mutation tester for the changed Python lines.

Each mutant flips one operator or constant on an added line; a mutant is killed when the
generated tests fail against it. mutation score = killed / total.
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

SWAP = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult,
        ast.Mod: ast.FloorDiv, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt,
        ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.And: ast.Or, ast.Or: ast.And, ast.In: ast.NotIn,
        ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}


def _sites(tree: ast.AST, lines: set[int]) -> list[tuple[ast.AST, str]]:
    sites = []
    for node in ast.walk(tree):
        if getattr(node, "lineno", None) not in lines:
            continue
        if isinstance(node, (ast.BinOp, ast.BoolOp)) and type(node.op) in SWAP:
            sites.append((node, "op"))
        elif isinstance(node, ast.Compare) and type(node.ops[0]) in SWAP:
            sites.append((node, "cmp"))
        elif isinstance(node, ast.Constant) and type(node.value) in (int, float) and not isinstance(node.value, bool):
            sites.append((node, "num"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            sites.append((node, "bool"))
    return sites


def _apply(node: ast.AST, kind: str) -> str:
    if kind == "op":
        old = type(node.op)
        node.op = SWAP[old]()
        return f"{old.__name__} -> {type(node.op).__name__}"
    if kind == "cmp":
        old = type(node.ops[0])
        node.ops[0] = SWAP[old]()
        return f"{old.__name__} -> {type(node.ops[0]).__name__}"
    if kind == "num":
        old = node.value
        node.value = old + 1
        return f"{old} -> {node.value}"
    node.value = not node.value
    return f"{not node.value} -> {node.value}"


def run(workdir: Path, changed: dict[str, set[int]], max_mutants: int = 30) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=os.pathsep.join([str(workdir), str(workdir / "src")]))
    if not (workdir / "uf_tests").exists():
        return {"total": 0, "killed": 0, "score": None, "survivors": []}
    total = killed = 0
    survivors = []
    for path, lines in changed.items():
        if not path.endswith(".py"):
            continue
        f = workdir / path
        original = f.read_text(encoding="utf-8")
        n_sites = len(_sites(ast.parse(original), lines))
        for i in range(n_sites):
            if total >= max_mutants:
                break
            tree = ast.parse(original)
            node, kind = _sites(tree, lines)[i]
            desc = _apply(node, kind)
            f.write_text(ast.unparse(tree), encoding="utf-8")
            try:
                r = subprocess.run([sys.executable, "-m", "pytest", "uf_tests", "-x", "-q", "-p", "no:cacheprovider"],
                                   cwd=workdir, env=env, capture_output=True, timeout=60)
                dead = r.returncode != 0
            except subprocess.TimeoutExpired:
                dead = True
            finally:
                f.write_text(original, encoding="utf-8")
            total += 1
            killed += dead
            if not dead:
                survivors.append(f"{path}:{node.lineno} {desc}")
    return {"total": total, "killed": killed, "score": round(killed / total, 3) if total else None,
            "survivors": survivors}
