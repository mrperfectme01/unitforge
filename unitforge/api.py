"""FastAPI service.

POST /api/runs            queue a run (PR URL, or a server-side repo path + diff); 202 + run id
GET  /api/runs/{id}       status and, when finished, metrics and generated tests
GET  /runs/{id}           HTML report
POST /webhooks/github     GitHub `pull_request` webhook (HMAC-verified): runs and comments on the PR
GET  /healthz             liveness
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from . import __version__, cli, github, report
from .config import settings

log = logging.getLogger(__name__)
app = FastAPI(title="UnitForge", version=__version__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="unitforge-run")
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


class RunRequest(BaseModel):
    """A run on a GitHub PR (pr_url), or on a server-side checkout (repo_path + diff)."""

    pr_url: str | None = None
    repo_path: str | None = None
    diff: str | None = None
    max_attempts: int | None = Field(default=None, ge=1, le=6)
    comment: bool = False  # post / update the summary comment on the PR


def _set(run_id: str, **kw) -> None:
    with _lock:
        _jobs.setdefault(run_id, {"run_id": run_id}).update(kw)


def _work(run_id: str, req: RunRequest) -> None:
    _set(run_id, status="running", started=time.time())
    try:
        if req.pr_url:
            s = cli.run_pr(req.pr_url, req.max_attempts, comment=req.comment, run_id=run_id)
        else:
            s = cli.execute(
                Path(req.repo_path or "."), req.diff or "", req.max_attempts, source=req.repo_path or "", run_id=run_id
            )
        _set(run_id, status="succeeded", finished=time.time(), metrics=s["metrics"], comment_url=s.get("comment_url"))
    except Exception as e:  # surface the failure on the job instead of losing it in a thread
        log.exception("run %s failed", run_id)
        _set(run_id, status="failed", finished=time.time(), error=f"{type(e).__name__}: {e}")


def submit(req: RunRequest) -> str:
    run_id = uuid.uuid4().hex[:8]
    _set(run_id, status="queued", created=time.time(), source=req.pr_url or req.repo_path)
    _pool.submit(_work, run_id, req)
    return run_id


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok", "version": __version__}


@app.post("/api/runs", status_code=202)
def create_run(req: RunRequest, wait: bool = False):
    if not req.pr_url and not (req.repo_path and req.diff):
        raise HTTPException(400, "give pr_url, or repo_path and diff")
    if req.pr_url:
        try:
            github.parse_pr_url(req.pr_url)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    if req.repo_path and not Path(req.repo_path).is_dir():
        raise HTTPException(400, "repo_path is not a directory on the server")
    run_id = submit(req)
    if wait:
        while _jobs[run_id]["status"] in ("queued", "running"):
            time.sleep(0.5)
        return JSONResponse(get_run(run_id), status_code=200)
    return {"run_id": run_id, "status": "queued", "status_url": f"/api/runs/{run_id}", "report": f"/runs/{run_id}"}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict:
    job = _jobs.get(run_id)
    p = report.runs_dir() / run_id / "report.json"
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        return {
            "status": "succeeded",
            **(job or {}),
            "metrics": data["metrics"],
            "tests": data["tests"],
            "report": f"/runs/{run_id}",
        }
    if job:
        return job
    raise HTTPException(404, "unknown run")


@app.get("/runs/{run_id}", response_class=HTMLResponse)
def run_page(run_id: str) -> str:
    if not run_id.isalnum():
        raise HTTPException(404)
    p = report.runs_dir() / run_id / "report.html"
    if not p.exists():
        raise HTTPException(404)
    return p.read_text(encoding="utf-8")


@app.post("/webhooks/github", status_code=202)
async def github_webhook(
    request: Request, x_github_event: str = Header(""), x_hub_signature_256: str | None = Header(None)
):
    secret = settings().webhook_secret
    body = await request.body()
    if not secret:
        raise HTTPException(503, "GITHUB_WEBHOOK_SECRET is not configured")
    if not github.verify_signature(secret, body, x_hub_signature_256):
        raise HTTPException(401, "bad signature")
    if x_github_event == "ping":
        return {"status": "pong"}
    if x_github_event != "pull_request":
        return {"status": "ignored", "reason": f"event {x_github_event}"}
    payload = json.loads(body)
    if payload.get("action") not in ("opened", "synchronize", "reopened", "ready_for_review"):
        return {"status": "ignored", "reason": f"action {payload.get('action')}"}
    pr = payload["pull_request"]
    if pr.get("draft"):
        return {"status": "ignored", "reason": "draft"}
    run_id = submit(RunRequest(pr_url=pr["html_url"], comment=True))
    return {"status": "queued", "run_id": run_id}


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    runs = sorted(report.runs_dir().glob("*/report.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    if runs:
        return report.render(json.loads(runs[0].read_text(encoding="utf-8")))
    return "<h1>UnitForge</h1><p>No runs yet. POST /api/runs or see /docs.</p>"
