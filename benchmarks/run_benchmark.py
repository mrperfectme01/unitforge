"""Run UnitForge on every PR in benchmarks/prs.json and record the results.

Resumable: a PR with a results file is skipped unless --force. Each run is isolated in its own
checkout; failures are recorded, not hidden. Writes benchmarks/results/*.json and docs/benchmark.md.

    python benchmarks/run_benchmark.py [--only REPO#N] [--force]
"""

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from unitforge import cli  # noqa: E402

RESULTS = ROOT / "benchmarks" / "results"


def run_one(pr: dict) -> dict:
    t0 = time.time()
    try:
        s = cli.run_pr(pr["url"], run_id=f"bench{pr['number']}")
        return {
            **pr,
            "status": "ok",
            "seconds": round(time.time() - t0, 1),
            "metrics": s["metrics"],
            "targets": s["targets"],
            "guardrail_findings": s["guardrail_findings"],
            "timings": s["timings"],
            "tests": s["tests"],
        }
    except Exception as e:
        return {
            **pr,
            "status": "error",
            "seconds": round(time.time() - t0, 1),
            "error": f"{type(e).__name__}: {e}",
            "trace": traceback.format_exc()[-2000:],
        }


def pct(v):
    return "–" if v is None else f"{v * 100:.0f}%"


def write_markdown(rows: list[dict]) -> None:
    ok = [r for r in rows if r["status"] == "ok"]
    scored = [r for r in ok if r["metrics"]["generated_tests"]]
    lines = [
        "# Benchmark: real merged pull requests",
        "",
        "UnitForge's offline writer (no LLM) run on merged PRs from popular zero-dependency Python libraries.",
        "PRs were chosen by the fixed rules in [select_prs.py](../benchmarks/select_prs.py), not by hand.",
        "Raw results, including every generated test, are in [benchmarks/results](../benchmarks/results).",
        "",
        f"- PRs attempted: **{len(rows)}**, completed: **{len(ok)}**, errors: **{len(rows) - len(ok)}**",
        f"- PRs where the writer produced at least one passing test: **{len(scored)}**",
    ]
    if scored:
        tot = lambda k: sum(r["metrics"][k] for r in scored)  # noqa: E731
        lines += [
            f"- Generated tests: **{tot('generated_tests')}** ({tot('passing_tests')} passing after repair, "
            f"{tot('quarantined_tests')} quarantined)",
        ]
        lines_cov = sum(r["metrics"]["changed_executable_lines"] for r in scored)
        before = sum(r["metrics"]["coverage_by_lang"]["python"]["covered_before"] for r in scored)
        after = sum(r["metrics"]["coverage_by_lang"]["python"]["covered_after"] for r in scored)
        mt = sum((r["metrics"]["mutation"] or {}).get("total", 0) for r in scored)
        mk = sum((r["metrics"]["mutation"] or {}).get("killed", 0) for r in scored)
        mb = sum((r["metrics"]["mutation"] or {}).get("killed_before", 0) for r in scored)
        lines += [
            f"- Changed executable lines covered (pooled): **{before}/{lines_cov} → {after}/{lines_cov}**",
            f"- Mutants killed (pooled): **{mb}/{mt} → {mk}/{mt}** (existing tests → existing + generated)",
        ]
    lines += [
        "",
        "| PR | changed units | tests (pass) | existing tests ran (pass) | changed-line coverage | "
        "mutation score | time | notes |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        name = f"[{r['repo']}#{r['number']}]({r['url']})"
        if r["status"] != "ok":
            lines.append(f"| {name} | | | | | | {r['seconds']}s | error: `{r['error'][:80]}` |")
            continue
        m = r["metrics"]
        mut = m.get("mutation") or {}
        ex = m.get("existing_tests", {})
        notes = []
        if not m["changed_units"]:
            notes.append("no public function changed")
        elif not m["generated_tests"]:
            notes.append("no test written (unsupported inputs)")
        if r.get("guardrail_findings"):
            notes.append(f"guardrail flagged {len(r['guardrail_findings'])}")
        lines.append(
            f"| {name} | {m['changed_units']} | {m['generated_tests']} ({m['passing_tests']}) | "
            f"{ex.get('ran', 0)} ({ex.get('passed', 0)}) | "
            f"{pct(m['changed_line_coverage_before'])} → {pct(m['changed_line_coverage_after'])} | "
            f"{pct(mut.get('score_before'))} → {pct(mut.get('score'))} "
            f"({mut.get('killed', 0)}/{mut.get('total', 0)}) | "
            f"{r['seconds']}s | {'; '.join(notes)} |"
        )
    lines += [
        "",
        "Columns: *existing tests ran (pass)* counts the repo's own tests that the baseline run executed; "
        'when it is 0 the "before" numbers are not meaningful. Mutation scores count only mutants on '
        "changed lines; mutants that do not compile are excluded.",
        "",
    ]
    (ROOT / "docs" / "benchmark.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    os.environ.setdefault("UNITFORGE_OFFLINE", "1")
    os.environ.setdefault("UNITFORGE_MAX_MUTANTS", "40")
    prs = json.loads((ROOT / "benchmarks" / "prs.json").read_text())["prs"]
    RESULTS.mkdir(parents=True, exist_ok=True)
    rows = []
    for pr in prs:
        key = f"{pr['repo'].replace('/', '__')}__{pr['number']}"
        out = RESULTS / f"{key}.json"
        if a.only and a.only != f"{pr['repo']}#{pr['number']}":
            if out.exists():
                rows.append(json.loads(out.read_text()))
            continue
        if out.exists() and not a.force:
            rows.append(json.loads(out.read_text()))
            continue
        print(f"== {pr['repo']}#{pr['number']} {pr['title']}", flush=True)
        r = run_one(pr)
        out.write_text(json.dumps(r, indent=2, default=list), encoding="utf-8")
        print(f"   {r['status']} in {r['seconds']}s", r.get("error", ""), flush=True)
        rows.append(r)
    write_markdown(rows)


if __name__ == "__main__":
    main()
