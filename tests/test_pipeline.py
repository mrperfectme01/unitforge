import os
from pathlib import Path

from unitforge import graph

ROOT = Path(__file__).resolve().parent.parent


def test_end_to_end_offline():
    os.environ["UNITFORGE_OFFLINE"] = "1"
    diff = (ROOT / "examples" / "shop.diff").read_text()
    s = graph.run(ROOT / "examples" / "shop", diff, "pytest-e2e")
    m = s["metrics"]
    assert m["generated_tests"] > 0 and m["passing_tests"] == m["generated_tests"]
    assert m["coverage_gain"] > 0
    assert m["mutation"]["total"] > 0
    assert s["guardrail_findings"], "the planted injection comment should be flagged"
