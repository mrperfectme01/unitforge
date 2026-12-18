"""Turn a finished graph state into JSON and a one-page HTML report."""
from __future__ import annotations

import html
import json
from pathlib import Path

RUNS = Path(__file__).resolve().parent.parent / "runs"


def summarize(state: dict) -> dict:
    return {
        "run_id": state["run_id"], "repo": state["repo"], "writer": state.get("writer"),
        "index_backend": state.get("index_backend"), "metrics": state["metrics"],
        "targets": [t["qualname"] + f" ({t['lang']})" for t in state["targets"]],
        "guardrail_findings": state.get("guardrail_findings", []),
        "blocked_tests": state.get("blocked_tests", []),
        "tests": state["tests"], "cases": state["result"]["generated_cases"], "log": state["log"],
    }


def save(summary: dict) -> Path:
    d = RUNS / summary["run_id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for name, code in summary["tests"].items():
        (d / name).write_text(code, encoding="utf-8")
    (d / "report.html").write_text(render(summary), encoding="utf-8")
    return d


def _pct(v):
    return "n/a" if v is None else f"{v * 100:.0f}%"


def render(s: dict) -> str:
    m, e = s["metrics"], html.escape
    mut = m.get("mutation") or {}
    tiles = [("Changed units", m["changed_units"]),
             ("Generated tests passing", f"{m['passing_tests']}/{m['generated_tests']}"),
             ("Changed-line coverage", f"{_pct(m['changed_line_coverage_before'])} → {_pct(m['changed_line_coverage_after'])}"),
             ("Coverage gain", ("+" if (m["coverage_gain"] or 0) >= 0 else "") + _pct(m["coverage_gain"])),
             ("Mutation score", f"{_pct(mut.get('score'))} <small>({mut.get('killed', 0)}/{mut.get('total', 0)} killed)</small>"),
             ("Agent attempts", m["attempts"])]
    tile_html = "".join(f"<div class=tile><div class=k>{k}</div><div class=v>{v}</div></div>" for k, v in tiles)
    log = "".join(f"<tr><td class=ag>{e(l['agent'])}</td><td>{e(l['msg'])}</td></tr>" for l in s["log"])
    cases = "".join(f"<tr><td>{'✅' if c['ok'] else '❌'}</td><td>{e(c['file'])}</td><td>{e(c['name'])}</td></tr>"
                    for c in s["cases"])
    guard = "".join(f"<li><code>{e(g)}</code></li>" for g in s["guardrail_findings"]) or "<li>none</li>"
    surv = "".join(f"<li><code>{e(x)}</code></li>" for x in mut.get("survivors", [])) or "<li>none</li>"
    files = "".join(f"<details><summary>{e(n)}</summary><pre>{e(c)}</pre></details>" for n, c in s["tests"].items())
    return f"""<!DOCTYPE html><html><head><meta charset=utf-8><title>UnitForge run {e(s['run_id'])}</title>
<style>
body{{font-family:Segoe UI,system-ui,sans-serif;margin:0;background:#f6f7f9;color:#1c2330}}
header{{background:#14213d;color:#fff;padding:18px 32px}} header h1{{margin:0;font-size:22px}}
header p{{margin:4px 0 0;opacity:.8;font-size:13px}} main{{padding:20px 32px;max-width:1200px}}
.tiles{{display:grid;grid-template-columns:repeat(6,1fr);gap:12px;margin-bottom:18px}}
.tile{{background:#fff;border-radius:8px;padding:12px 14px;box-shadow:0 1px 2px #0001}}
.k{{font-size:12px;color:#5b6577}} .v{{font-size:20px;font-weight:600;margin-top:4px}} small{{font-size:12px;color:#5b6577}}
.grid{{display:grid;grid-template-columns:1.3fr 1fr;gap:16px}} section{{background:#fff;border-radius:8px;padding:12px 16px;box-shadow:0 1px 2px #0001;margin-bottom:16px}}
h2{{font-size:15px;margin:0 0 8px}} table{{border-collapse:collapse;width:100%;font-size:13px}} td{{padding:4px 6px;border-top:1px solid #eef0f3;vertical-align:top}}
.ag{{font-weight:600;color:#3a5a9b;white-space:nowrap}} pre{{background:#0f1726;color:#d7e0f0;padding:10px;border-radius:6px;font-size:12px;overflow:auto;max-height:260px}}
ul{{margin:4px 0;padding-left:18px;font-size:13px}} code{{font-size:12px}} summary{{cursor:pointer;font-size:13px;margin:4px 0}}
</style></head><body>
<header><h1>UnitForge · agentic test generation</h1>
<p>run <b>{e(s['run_id'])}</b> · repo {e(Path(s['repo']).name)} · writer <b>{e(s['writer'] or '')}</b> · index {e(s['index_backend'] or '')}
 · targets: {e(', '.join(s['targets']))}</p></header>
<main><div class=tiles>{tile_html}</div>
<div class=grid><div>
<section><h2>Agent trace (LangGraph)</h2><table>{log}</table></section>
<section><h2>Generated test files</h2>{files}</section></div><div>
<section><h2>Generated test results</h2><table>{cases}</table></section>
<section><h2>Prompt-injection guardrail (diff input)</h2><ul>{guard}</ul></section>
<section><h2>Surviving mutants</h2><ul>{surv}</ul></section></div></div></main></body></html>"""
