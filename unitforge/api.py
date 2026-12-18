"""FastAPI service: POST a PR URL (or a local repo + diff) and get generated tests and scores back."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from . import cli, report
from .diff import fetch_pr_diff

app = FastAPI(title="UnitForge", version="0.1.0")


class RunRequest(BaseModel):
    pr_url: str | None = None
    repo_path: str | None = None
    diff: str | None = None
    max_attempts: int = 3


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/api/runs")
def create_run(req: RunRequest):
    if req.pr_url:
        repo, diff = cli.checkout_pr(req.pr_url), fetch_pr_diff(req.pr_url)
    elif req.repo_path and req.diff:
        repo, diff = Path(req.repo_path), req.diff
    else:
        raise HTTPException(400, "give pr_url, or repo_path and diff")
    s = cli.execute(repo, diff, req.max_attempts)
    return {"run_id": s["run_id"], "metrics": s["metrics"], "tests": s["tests"], "report": f"/runs/{s['run_id']}"}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    p = report.RUNS / run_id / "report.json"
    if not p.exists():
        raise HTTPException(404)
    return json.loads(p.read_text(encoding="utf-8"))


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(run_id: str):
    p = report.RUNS / run_id / "report.html"
    if not p.exists():
        raise HTTPException(404)
    return p.read_text(encoding="utf-8")


@app.get("/", response_class=HTMLResponse)
def index():
    runs = sorted(report.RUNS.glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if runs:
        return report.render(json.loads(runs[0].read_text(encoding="utf-8")))
    return "<h1>UnitForge</h1><p>No runs yet. POST /api/runs</p>"
