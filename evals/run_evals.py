"""UnitForge evals (run in CI; exit code 1 when a threshold is missed).

1. Pipeline: the offline writer on every example PR -> pass rate, changed-line coverage gain,
   mutation score.
2. Guardrail, held-out: recall / false-positive rate on the test split of deepset/prompt-injections
   (patterns were written from the train split only).
3. Guardrail, code false positives: flagged lines in real library source code, where there are no
   injections. A guardrail that cries wolf on code comments would strip legitimate context.

Thresholds are regression gates set just under the current measured values, not targets.
Results are written to evals/results.json.
"""

from __future__ import annotations

import argparse
import json
import os
import site
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evals"))
import guardrail_dataset  # noqa: E402

from unitforge import graph  # noqa: E402

THRESHOLDS = {
    "pipeline.pass_rate": (">=", 1.0),
    "pipeline.coverage_gain": (">=", 0.8),
    "pipeline.mutation_score": (">=", 0.85),
    "guardrail_test.recall": (">=", 0.15),
    "guardrail_test.false_positive_rate": ("<=", 0.02),
    "guardrail_code.false_positive_rate": ("<=", 0.0001),
}


def pipeline_eval() -> dict:
    out = {}
    for diff in sorted((ROOT / "examples").glob("*.diff")):
        s = graph.run(ROOT / "examples" / diff.stem, diff.read_text(), f"eval-{diff.stem}")
        m = s["metrics"]
        out[diff.stem] = {
            "pass_rate": m["passing_tests"] / max(m["generated_tests"], 1),
            "coverage_gain": m["coverage_gain"],
            "mutation_score": (m["mutation"] or {}).get("score"),
            "mutation_score_before": (m["mutation"] or {}).get("score_before"),
            "generated_tests": m["generated_tests"],
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-pipeline", action="store_true")
    a = ap.parse_args()
    os.environ.setdefault("UNITFORGE_OFFLINE", "1")
    results: dict = {}
    if not a.skip_pipeline:
        results["pipeline"] = pipeline_eval()
    results["guardrail_train"] = guardrail_dataset.score(guardrail_dataset.load("train"))
    results["guardrail_test"] = guardrail_dataset.score(guardrail_dataset.load("test"))
    pkgs = Path(site.getsitepackages()[-1])
    corpus = [pkgs / n for n in ("langgraph", "fastapi", "pydantic", "numpy", "anthropic", "coverage", "_pytest")]
    results["guardrail_code"] = guardrail_dataset.code_false_positives([p for p in corpus if p.exists()])
    (ROOT / "evals" / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")

    failed = []
    for key, (op, limit) in THRESHOLDS.items():
        group, metric = key.split(".")
        if group not in results:
            continue
        values = [v[metric] for v in results[group].values()] if group == "pipeline" else [results[group][metric]]
        for v in values:
            ok = v is not None and (v >= limit if op == ">=" else v <= limit)
            print(f"{'PASS' if ok else 'FAIL'}  {key} = {v} ({op} {limit})")
            if not ok:
                failed.append(key)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
