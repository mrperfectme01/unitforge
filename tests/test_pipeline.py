import pytest
from conftest import EXAMPLE, ROOT

from unitforge import cli


@pytest.mark.slow
def test_end_to_end_offline(monkeypatch):
    monkeypatch.setenv("UNITFORGE_MAX_MUTANTS", "16")
    s = cli.execute(EXAMPLE, (ROOT / "examples" / "shop.diff").read_text(), source="example")
    m = s["metrics"]
    assert m["generated_tests"] > 20 and m["passing_tests"] == m["generated_tests"]
    assert m["coverage_by_lang"]["python"]["after"] == 1.0
    assert m["coverage_gain"] > 0.5
    assert m["mutation"]["total"] == 16 and m["mutation"]["score"] > m["mutation"]["score_before"]
    assert any(name.endswith("UnitForgeTest.java") for name in s["tests"])  # JUnit path ran
    assert s["guardrail_findings"], "the planted injection comment should be flagged"
    assert [x["agent"] for x in s["log"]][:3] == ["planner", "retriever", "writer"]
