"""Turn a finished graph state into report.json, report.md (the PR comment) and report.html."""

from __future__ import annotations

import html
import json
from pathlib import Path

from .config import settings


def runs_dir() -> Path:
    d = settings().runs_dir
    return Path(d) if d else Path(__file__).resolve().parent.parent / "runs"


def summarize(state: dict, source: str = "") -> dict:
    return {
        "run_id": state["run_id"],
        "repo": state["repo"],
        "source": source,
        "writer": state.get("writer"),
        "index_backend": state.get("index_backend"),
        "test_env": state.get("env", {}),
        "metrics": state["metrics"],
        "targets": [f"{t['qualname']} ({t['lang']})" for t in state["targets"]],
        "skipped_targets": state.get("skipped_targets", []),
        "guardrail_findings": state.get("guardrail_findings", []),
        "blocked_tests": state.get("blocked_tests", []),
        "context": {k: [f"{c['why']}: {c['qualname']}" for c in v] for k, v in state.get("context", {}).items()},
        "tests": state["tests"],
        "cases": state["result"]["generated_cases"],
        "log": state["log"],
        "timings": state.get("timings", {}),
    }


def save(summary: dict) -> Path:
    from .github import summary_markdown

    d = runs_dir() / summary["run_id"]
    (d / "tests").mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps(summary, indent=2, default=list), encoding="utf-8")
    (d / "report.md").write_text(summary_markdown(summary), encoding="utf-8")
    (d / "report.html").write_text(render(summary), encoding="utf-8")
    for name, code in summary["tests"].items():
        (d / "tests" / name).write_text(code, encoding="utf-8")
    return d


def _pct(v) -> str:
    return "n/a" if v is None else f"{v * 100:.0f}%"


def render(s: dict) -> str:
    m, e = s["metrics"], html.escape
    mut = m.get("mutation") or {}
    cov = m.get("coverage_by_lang", {})
    gain = m.get("coverage_gain")
    tiles = [
        ("Changed units", m["changed_units"]),
        ("Generated tests passing", f"{m['passing_tests']}/{m['generated_tests']}"),
        (
            "Changed-line coverage",
            f"{_pct(m['changed_line_coverage_before'])} → {_pct(m['changed_line_coverage_after'])}",
        ),
        ("Coverage gain", ("+" if (gain or 0) >= 0 else "") + _pct(gain)),
        (
            "Mutation score",
            f"{_pct(mut.get('score_before'))} → {_pct(mut.get('score'))}"
            f"<small>{mut.get('killed', 0)}/{mut.get('total', 0)} killed"
            + (f", {mut['timed_out']} by timeout" if mut.get("timed_out") else "")
            + "</small>",
        ),
        ("Agent attempts", m["attempts"]),
    ]
    tile_html = "".join(f"<div class=tile><div class=k>{k}</div><div class=v>{v}</div></div>" for k, v in tiles)
    lang_rows = ""
    for lang, c in cov.items():
        if c.get("lines"):
            ml = (mut.get("by_lang") or {}).get(lang, {})
            lang_rows += (
                f"<tr><td>{lang}</td><td>{c['covered_before']}/{c['lines']} → {c['covered_after']}/{c['lines']}"
                f"</td><td>{_pct(c['before'])} → {_pct(c['after'])}</td>"
                f"<td>{ml.get('killed', 0)}/{ml.get('total', 0)} ({_pct(ml.get('score'))})</td></tr>"
            )
    log = "".join(
        f"<tr><td class=ag>{e(x['agent'])}</td><td class=num>{x.get('seconds', '')}s</td><td>{e(x['msg'])}</td></tr>"
        for x in s["log"]
    )
    cases = "".join(
        f"<tr><td>{'✅' if c['ok'] else '❌'}</td><td>{e(c['file'])}</td><td>{e(c['name'])}</td></tr>"
        for c in s["cases"]
    )
    guard = "".join(f"<li><code>{e(g)}</code></li>" for g in s["guardrail_findings"]) or "<li>none</li>"
    surv = "".join(f"<li><code>{e(x)}</code></li>" for x in mut.get("survivors", [])[:20]) or "<li>none</li>"
    more = len(mut.get("survivors", [])) - 20
    if more > 0:
        surv += f"<li>… {more} more in report.json</li>"
    files = "".join(f"<details><summary>{e(n)}</summary><pre>{e(c)}</pre></details>" for n, c in s["tests"].items())
    usage = m.get("usage") or {}
    cost = (
        (
            f" · {usage.get('input_tokens', 0):,} in / {usage.get('output_tokens', 0):,} out tokens"
            f" · est. ${m.get('estimated_cost_usd', 0)}"
        )
        if usage.get("input_tokens")
        else ""
    )
    return f"""<!DOCTYPE html><html lang=en><head><meta charset=utf-8><title>UnitForge run {e(s["run_id"])}</title>
<style>
body{{font-family:Segoe UI,system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1c2330}}
header{{background:#14213d;color:#fff;padding:18px 32px}} header h1{{margin:0;font-size:22px}}
header p{{margin:4px 0 0;opacity:.85;font-size:13px}} main{{padding:20px 32px;max-width:1320px}}
.tiles{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin-bottom:18px}}
.tile{{background:#fff;border-radius:8px;padding:12px 14px;box-shadow:0 1px 2px #0001}}
.k{{font-size:12px;color:#5b6577}} .v{{font-size:20px;font-weight:600;margin-top:4px}}
.v small{{display:block;font-size:12px;font-weight:400;color:#5b6577}}
.grid{{display:grid;grid-template-columns:1.25fr 1fr;gap:16px}}
section{{background:#fff;border-radius:8px;padding:12px 16px;box-shadow:0 1px 2px #0001;margin-bottom:16px}}
h2{{font-size:15px;margin:0 0 8px}} table{{border-collapse:collapse;width:100%;font-size:13px}}
td,th{{padding:4px 6px;border-top:1px solid #eef0f3;vertical-align:top;text-align:left}}
th{{font-weight:600;color:#5b6577;border-top:0}}
.ag{{font-weight:600;color:#3a5a9b;white-space:nowrap}} .num{{color:#5b6577;white-space:nowrap;text-align:right}}
pre{{background:#0f1726;color:#d7e0f0;padding:10px;border-radius:6px;font-size:12px;overflow:auto;max-height:280px}}
ul{{margin:4px 0;padding-left:18px;font-size:13px}} code{{font-size:12px}}
summary{{cursor:pointer;font-size:13px;margin:4px 0}}
.scroll{{max-height:520px;overflow:auto}}
</style></head><body>
<header><h1>UnitForge · agentic test generation</h1>
<p>run <b>{e(s["run_id"])}</b> · {e(s.get("source") or Path(s["repo"]).name)} · writer <b>{e(s["writer"] or "")}</b>
 · index {e(s["index_backend"] or "")}{e(cost)}</p></header>
<main><div class=tiles>{tile_html}</div>
<div class=grid><div>
<section><h2>Agent trace (LangGraph)</h2><table>{log}</table></section>
<section><h2>By language</h2><table><tr><th>language</th><th>changed lines covered</th><th>coverage</th>
<th>mutants killed</th></tr>{lang_rows}</table></section>
<section><h2>Generated test files</h2>{files}</section></div><div>
<section><h2>Generated test results</h2><div class=scroll><table>{cases}</table></div></section>
<section><h2>Prompt-injection guardrail (PR input)</h2><ul>{guard}</ul></section>
<section><h2>Surviving mutants</h2><ul>{surv}</ul></section></div></div></main></body></html>"""
