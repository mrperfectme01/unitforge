r"""The UnitForge agent graph (LangGraph).

planner -> retriever -> writer -> guard -> executor --(failures & attempts left)--> repairer -> guard ...
                                                     \-> scorer -> END
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from . import guardrails, mutation, sandbox
from .chunker import chunk_repo
from .diff import parse_unified_diff
from .generators import make_writer
from .store import get_store


class State(TypedDict, total=False):
    run_id: str
    repo: str
    diff: str
    max_attempts: int
    changed: dict[str, set[int]]
    targets: list[dict]
    context: dict[str, list[dict]]
    tests: dict[str, str]
    attempts: int
    result: dict
    failures: dict[str, list[str]]
    guardrail_findings: list[str]
    blocked_tests: list[str]
    workdir: str
    metrics: dict
    log: list[dict]
    writer: str
    index_backend: str


def _log(state: State, agent: str, msg: str) -> list[dict]:
    return state.get("log", []) + [{"t": round(time.time(), 2), "agent": agent, "msg": msg}]


def planner(state: State) -> State:
    changes = [c for c in parse_unified_diff(state["diff"]) if c.lang]
    changed = {c.path: c.added_lines for c in changes}
    findings = guardrails.scan("\n".join(t for c in changes for t in c.added_text))
    chunks = chunk_repo(state["repo"])
    targets = [c.to_dict() for c in chunks
               if c.path in changed and c.kind in ("function", "method")
               and not c.name.startswith("_") and changed[c.path] & set(range(c.start, c.end + 1))]
    msg = f"{len(changes)} changed files, {len(targets)} changed units: " + ", ".join(t["qualname"] for t in targets)
    if findings:
        msg += f" | guardrail flagged {len(findings)} injection-like line(s) in the diff"
    return {"changed": changed, "targets": targets, "guardrail_findings": findings, "attempts": 0,
            "log": _log(state, "planner", msg)}


def retriever(state: State) -> State:
    chunks = chunk_repo(state["repo"])
    store = get_store(state["run_id"])
    store.add(chunks)
    ctx = {}
    for t in state["targets"]:
        hits = store.search(t["code"], k=3, exclude={t["id"]})
        ctx[t["id"]] = [{**h.to_dict(), "score": round(s, 3)} for h, s in hits]
    return {"context": ctx, "index_backend": store.backend,
            "log": _log(state, "retriever", f"indexed {len(chunks)} AST chunks ({store.backend}); "
                        f"retrieved {sum(len(v) for v in ctx.values())} related chunks")}


def writer(state: State) -> State:
    w = make_writer(Path(state["repo"]))
    tests = w.write(state["targets"], state["context"])
    n = sum(c.count("def test_") + c.count("@Test") for c in tests.values())
    return {"tests": tests, "writer": w.name,
            "log": _log(state, "writer", f"{w.name}: wrote {len(tests)} test files, {n} tests")}


def guard(state: State) -> State:
    kept, blocked = {}, list(state.get("blocked_tests", []))
    for name, code in state["tests"].items():
        bad = guardrails.check_generated(code, "java" if name.endswith(".java") else "python")
        (blocked.append(f"{name}: {bad}") if bad else kept.__setitem__(name, code))
    return {"tests": kept, "blocked_tests": blocked,
            "log": _log(state, "guard", f"{len(kept)} test files passed output checks, {len(blocked)} blocked")}


def executor(state: State) -> State:
    workdir = Path(state.get("workdir") or sandbox.copy_repo(Path(state["repo"])))
    py = sandbox.run_python(workdir, {k: v for k, v in state["tests"].items() if k.endswith(".py")},
                            {p: l for p, l in state["changed"].items() if p.endswith(".py")})
    jv = sandbox.run_java(workdir, state["tests"])
    cases = py["cases"] + jv["cases"]
    gen = [c for c in cases if c["file"].startswith("test_uf_") or c["file"].endswith("UnitForgeTest.java")]
    failures: dict[str, list[str]] = {}
    for c in gen:
        if not c["ok"]:
            key = c["file"] if c["file"].endswith(".java") else c["file"] + ".py"
            failures.setdefault(key, []).append(c["name"])
    passed = sum(c["ok"] for c in gen)
    return {"workdir": str(workdir), "result": {"python": py, "java": jv, "generated_cases": gen},
            "failures": failures, "attempts": state["attempts"] + 1,
            "log": _log(state, "executor", f"attempt {state['attempts'] + 1}: {passed}/{len(gen)} generated tests pass")}


def repairer(state: State) -> State:
    w = make_writer(Path(state["repo"]))
    out = state["result"]["python"]["output"] + state["result"]["java"]["output"]
    tests = w.repair(state["tests"], state["failures"], output=out)
    return {"tests": tests, "log": _log(state, "repairer", f"fed {sum(map(len, state['failures'].values()))} "
                                        f"failures back to {w.name}")}


def route(state: State) -> str:
    return "repairer" if state["failures"] and state["attempts"] < state.get("max_attempts", 3) else "scorer"


def scorer(state: State) -> State:
    workdir = Path(state["workdir"])
    py_changed = {p: l for p, l in state["changed"].items() if p.endswith(".py")}
    base = sandbox.run_python(workdir, {}, py_changed, generated=False)
    final = sandbox.run_python(workdir, {k: v for k, v in state["tests"].items() if k.endswith(".py")}, py_changed)
    ex = {p: final["executable"].get(p) or base["executable"].get(p, set()) for p in py_changed}
    n_ex = sum(len(v) for v in ex.values())
    cov = lambda r: sum(len(r["covered"].get(p, set()) & ex[p]) for p in ex)
    before, after = cov(base), cov(final)
    mut_before = mutation.run(workdir, py_changed) if final["cases"] else {}
    gen = state["result"]["generated_cases"]
    metrics = {
        "changed_units": len(state["targets"]),
        "generated_tests": len(gen),
        "passing_tests": sum(c["ok"] for c in gen),
        "attempts": state["attempts"],
        "changed_executable_lines": n_ex,
        "changed_line_coverage_before": round(before / n_ex, 3) if n_ex else None,
        "changed_line_coverage_after": round(after / n_ex, 3) if n_ex else None,
        "coverage_gain": round((after - before) / n_ex, 3) if n_ex else None,
        "mutation": mut_before,
        "java_tests_run": len(state["result"]["java"]["cases"]),
    }
    return {"metrics": metrics, "log": _log(state, "scorer",
            f"changed-line coverage {before}/{n_ex} -> {after}/{n_ex}; mutation score "
            f"{mut_before.get('score')} ({mut_before.get('killed')}/{mut_before.get('total')})")}


def build_graph():
    g = StateGraph(State)
    for name, fn in [("planner", planner), ("retriever", retriever), ("writer", writer), ("guard", guard),
                     ("executor", executor), ("repairer", repairer), ("guard_repair", guard), ("scorer", scorer)]:
        g.add_node(name, fn)
    g.set_entry_point("planner")
    g.add_edge("planner", "retriever")
    g.add_edge("retriever", "writer")
    g.add_edge("writer", "guard")
    g.add_edge("guard", "executor")
    g.add_conditional_edges("executor", route, {"repairer": "repairer", "scorer": "scorer"})
    g.add_edge("repairer", "guard_repair")
    g.add_edge("guard_repair", "executor")
    g.add_edge("scorer", END)
    return g.compile()


def run(repo: str | Path, diff: str, run_id: str, max_attempts: int = 3) -> dict[str, Any]:
    state = build_graph().invoke({"run_id": run_id, "repo": str(Path(repo).resolve()), "diff": diff,
                                  "max_attempts": max_attempts, "log": []})
    return state
