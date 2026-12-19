"""The UnitForge agent graph (LangGraph).

planner -> retriever -> writer -> guard -> executor --(failures and attempts left)--> repairer
                                              |                                         |
                                              |                     guard_repair <------+
                                              |                          |
                                              |<-------------------------+
                                              +--(all pass or budget spent)--> scorer -> END
"""

from __future__ import annotations

import functools
import logging
import time
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph

from . import guardrails, mutation, sandbox
from .chunker import chunk_repo
from .config import settings
from .diff import parse_unified_diff
from .generators import OfflineWriter, drop_failing, make_writer
from .store import Retriever, get_store

log = logging.getLogger(__name__)
MAX_TARGETS = 25


class State(TypedDict, total=False):
    run_id: str
    repo: str
    diff: str
    pr_text: str
    max_attempts: int
    workdir: str
    changed: dict[str, set[int]]
    chunks: list[dict]
    targets: list[dict]
    skipped_targets: list[str]
    context: dict[str, list[dict]]
    tests: dict[str, str]
    attempts: int
    result: dict
    failures: dict[str, list[str]]
    guardrail_findings: list[str]
    blocked_tests: list[str]
    metrics: dict
    log: list[dict]
    writer: str
    usage: dict
    index_backend: str
    timings: dict[str, float]
    env: dict
    _msg: str  # trace line; consumed by the node() wrapper, never stored


def _is_test_path(path: str) -> bool:
    p = Path(path)
    return (
        p.name.startswith("test_")
        or p.name.endswith("_test.py")
        or "tests" in p.parts
        or "test" in p.parts
        or p.stem.endswith("Test")
        or p.stem.endswith("Tests")
    )


def node(name: str):
    """Record wall time per node and append a trace line."""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(state: State) -> State:
            t0 = time.perf_counter()
            out = fn(state)
            msg = out.pop("_msg", "")
            timings = dict(state.get("timings", {}))
            timings[name] = round(timings.get(name, 0.0) + time.perf_counter() - t0, 2)
            out["timings"] = timings
            out["log"] = state.get("log", []) + [
                {"agent": name, "msg": msg, "seconds": round(time.perf_counter() - t0, 2)}
            ]
            log.info("[%s] %s", name, msg)
            return out

        return wrapper

    return deco


@node("planner")
def planner(state: State) -> State:
    changes = [c for c in parse_unified_diff(state["diff"]) if c.lang]
    workdir = sandbox.copy_repo(Path(state["repo"]))
    changed = {c.path: c.added_lines for c in changes if (workdir / c.path).exists()}
    findings = guardrails.scan("\n".join(t for c in changes for t in c.added_text) + "\n" + state.get("pr_text", ""))
    chunks = [c.to_dict() for c in chunk_repo(workdir)]
    candidates = [
        c
        for c in chunks
        if c["path"] in changed
        and c["kind"] in ("function", "method")
        and not c["name"].startswith("_")
        and not _is_test_path(c["path"])
        and changed[c["path"]] & set(range(c["start"], c["end"] + 1))
    ]
    targets, skipped = candidates[:MAX_TARGETS], [c["qualname"] for c in candidates[MAX_TARGETS:]]
    src_changed = {p: lines for p, lines in changed.items() if not _is_test_path(p)}
    env: dict = {"status": "skipped", "plan": {}, "seconds": 0.0, "error": ""}
    if settings().install_deps and any(p.endswith(".py") for p in src_changed):
        env = sandbox.prepare_python_env(workdir)
    msg = (
        f"{len(changes)} changed source files, {len(targets)} changed units"
        + (f" ({len(skipped)} over the cap skipped)" if skipped else "")
        + ": "
        + ", ".join(t["qualname"] for t in targets[:12])
        + (" ..." if len(targets) > 12 else "")
    )
    if env["status"] != "skipped":
        msg += f" | test env {env['status']} ({env['seconds']}s)"
    if findings:
        msg += f" | guardrail flagged {len(findings)} injection-like line(s)"
    return {
        "changed": src_changed,
        "chunks": chunks,
        "targets": targets,
        "skipped_targets": skipped,
        "guardrail_findings": findings,
        "attempts": 0,
        "workdir": str(workdir),
        "env": env,
        "_msg": msg,
    }


@node("retriever")
def retriever(state: State) -> State:
    from .chunker import Chunk

    chunks = [Chunk(**c) for c in state["chunks"]]
    store = get_store(state["run_id"])
    store.add(chunks)
    r = Retriever(chunks, store)
    ctx = {t["id"]: r.retrieve(t) for t in state["targets"]}
    whys: dict[str, int] = {}
    for hits in ctx.values():
        for h in hits:
            whys[h["why"]] = whys.get(h["why"], 0) + 1
    return {
        "context": ctx,
        "index_backend": store.backend,
        "_msg": f"indexed {len(chunks)} AST chunks ({store.backend}); retrieved "
        + ", ".join(f"{v} {k}" for k, v in sorted(whys.items())),
    }


@node("writer")
def writer(state: State) -> State:
    wd = Path(state["workdir"])
    w = make_writer(wd, state["chunks"])
    note = ""
    try:
        tests = w.write(state["targets"], state["context"])
    except Exception as e:  # API outage, auth error, rate limit after retries
        log.warning("writer %s failed (%s); falling back to offline writer", w.name, e)
        note = f" ({w.name} failed: {type(e).__name__}; fell back)"
        w = OfflineWriter(wd, state["chunks"])
        tests = w.write(state["targets"], state["context"])
    n = sum(c.count("def test_") + c.count("@Test") for c in tests.values())
    return {
        "tests": tests,
        "writer": w.name,
        "usage": dict(w.usage),
        "_msg": f"{w.name}{note}: wrote {len(tests)} test files, {n} tests",
    }


def _guard(state: State) -> State:
    kept, blocked = {}, list(state.get("blocked_tests", []))
    for name, code in state["tests"].items():
        bad = guardrails.check_generated(code, "java" if name.endswith(".java") else "python")
        if bad:
            blocked.append(f"{name}: {bad}")
        else:
            kept[name] = code
    return {
        "tests": kept,
        "blocked_tests": blocked,
        "_msg": f"{len(kept)} test files passed output checks, {len(blocked)} blocked",
    }


guard = node("guard")(_guard)
guard_repair = node("guard_repair")(_guard)


def _is_generated(case: dict) -> bool:
    return case["file"].startswith("test_uf_") or case["file"].endswith("UnitForgeTest.java")


def _execute(state: State, tests: dict[str, str]) -> tuple[dict, dict, list[dict]]:
    wd = Path(state["workdir"])
    py_changed = {p: lines for p, lines in state["changed"].items() if p.endswith(".py")}
    java_changed = {p: lines for p, lines in state["changed"].items() if p.endswith(".java")}
    py = sandbox.run_python(wd, tests, py_changed)
    jv = sandbox.run_java(wd, tests, java_changed)
    return py, jv, [c for c in py["cases"] + jv["cases"] if _is_generated(c)]


@node("executor")
def executor(state: State) -> State:
    py, jv, gen = _execute(state, state["tests"])
    failures: dict[str, list[str]] = {}
    for c in gen:
        if not c["ok"]:
            key = c["file"] if c["file"].endswith(".java") else c["file"] + ".py"
            failures.setdefault(key, []).append(c["name"])
    # a generated file that produced no results at all (import / collection error) counts as failing
    reported = {c["file"] if c["file"].endswith(".java") else c["file"] + ".py" for c in gen}
    for name in state["tests"]:
        if name not in reported:
            failures.setdefault(name, []).append("<compile>")
    passed = sum(c["ok"] for c in gen)
    return {
        "result": {"python": py, "java": jv, "generated_cases": gen},
        "failures": failures,
        "attempts": state["attempts"] + 1,
        "_msg": f"attempt {state['attempts'] + 1}: {passed}/{len(gen)} generated tests pass",
    }


@node("repairer")
def repairer(state: State) -> State:
    w = make_writer(Path(state["workdir"]), state["chunks"])
    out = state["result"]["python"]["output"] + state["result"]["java"]["output"]
    try:
        tests = w.repair(state["tests"], state["failures"], output=out)
    except Exception as e:
        log.warning("repair failed (%s); dropping failing tests", e)
        tests = drop_failing(state["tests"], state["failures"])
    usage = dict(state.get("usage", {}))
    for k, v in getattr(w, "usage", {}).items():
        usage[k] = usage.get(k, 0) + v
    n = sum(map(len, state["failures"].values()))
    return {"tests": tests, "usage": usage, "_msg": f"fed {n} failures back to {w.name}"}


def route(state: State) -> str:
    return "repairer" if state["failures"] and state["attempts"] < state.get("max_attempts", 3) else "scorer"


def _cov(base: dict, final: dict, changed: dict[str, set[int]]) -> dict:
    ex = {p: final["executable"].get(p) or base["executable"].get(p) or set() for p in changed}
    n = sum(len(v) for v in ex.values())
    before = sum(len(base["covered"].get(p, set()) & ex[p]) for p in ex)
    after = sum(len(final["covered"].get(p, set()) & ex[p]) for p in ex)
    return {
        "lines": n,
        "covered_before": before,
        "covered_after": after,
        "before": round(before / n, 3) if n else None,
        "after": round(after / n, 3) if n else None,
        "gain": round((after - before) / n, 3) if n else None,
    }


@node("scorer")
def scorer(state: State) -> State:
    wd = Path(state["workdir"])
    tests = state["tests"]
    quarantined = sum(len(v) for v in state.get("failures", {}).values())
    if quarantined:  # repair budget spent: keep only passing tests in the final suite
        tests = drop_failing(tests, state["failures"])
    py_changed = {p: lines for p, lines in state["changed"].items() if p.endswith(".py")}
    java_changed = {p: lines for p, lines in state["changed"].items() if p.endswith(".java")}
    base_py = sandbox.run_python(wd, {}, py_changed, generated=False)
    base_jv = sandbox.run_java(wd, {}, java_changed, generated=False)
    final_py, final_jv, gen = _execute(state, tests)
    cov_py, cov_jv = _cov(base_py, final_py, py_changed), _cov(base_jv, final_jv, java_changed)
    lines = cov_py["lines"] + cov_jv["lines"]
    before = cov_py["covered_before"] + cov_jv["covered_before"]
    after = cov_py["covered_after"] + cov_jv["covered_after"]
    covered = {**final_py["covered"], **final_jv["covered"]}
    mut = mutation.run(wd, state["changed"], covered=covered, line_tests=base_py.get("line_tests")) if gen else {}
    usage = state.get("usage", {})
    metrics = {
        "changed_units": len(state["targets"]),
        "skipped_units": len(state.get("skipped_targets", [])),
        "generated_tests": len(gen),
        "passing_tests": sum(c["ok"] for c in gen),
        "quarantined_tests": quarantined,
        "existing_tests": {
            "ran": len(base_py["cases"]) + len(base_jv["cases"]),
            "passed": sum(c["ok"] for c in base_py["cases"] + base_jv["cases"]),
        },
        "attempts": state["attempts"],
        "changed_executable_lines": lines,
        "changed_line_coverage_before": round(before / lines, 3) if lines else None,
        "changed_line_coverage_after": round(after / lines, 3) if lines else None,
        "coverage_gain": round((after - before) / lines, 3) if lines else None,
        "coverage_by_lang": {"python": cov_py, "java": cov_jv},
        "mutation": mut,
        "writer": state.get("writer"),
        "usage": usage,
    }
    if usage.get("input_tokens"):
        from .generators import PRICES

        pin, pout = PRICES.get(settings().model, (0, 0))
        metrics["estimated_cost_usd"] = round((usage["input_tokens"] * pin + usage["output_tokens"] * pout) / 1e6, 4)
    return {
        "metrics": metrics,
        "tests": tests,
        "result": {**state["result"], "generated_cases": gen},
        "_msg": f"changed-line coverage {before}/{lines} -> {after}/{lines}; mutation score "
        f"{mut.get('score_before')} -> {mut.get('score')} ({mut.get('killed')}/{mut.get('total')} killed)",
    }


def build_graph():
    g = StateGraph(State)
    for name, fn in [
        ("planner", planner),
        ("retriever", retriever),
        ("writer", writer),
        ("guard", guard),
        ("executor", executor),
        ("repairer", repairer),
        ("guard_repair", guard_repair),
        ("scorer", scorer),
    ]:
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


def run(repo: str | Path, diff: str, run_id: str, max_attempts: int | None = None, pr_text: str = "") -> dict[str, Any]:
    state = build_graph().invoke(
        {
            "run_id": run_id,
            "repo": str(Path(repo).resolve()),
            "diff": diff,
            "pr_text": pr_text,
            "max_attempts": max_attempts or settings().max_attempts,
            "log": [],
            "timings": {},
        }
    )
    return state
