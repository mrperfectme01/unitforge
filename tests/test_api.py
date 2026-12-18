import hashlib
import hmac
import json

from fastapi.testclient import TestClient

from unitforge import api

client = TestClient(api.app)


def _sig(secret, body):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_healthz():
    assert client.get("/healthz").json()["status"] == "ok"


def test_validation():
    assert client.post("/api/runs", json={}).status_code == 400
    assert client.post("/api/runs", json={"pr_url": "https://example.com/x"}).status_code == 400
    assert client.post("/api/runs", json={"repo_path": "/nope/nope", "diff": "x"}).status_code == 400
    assert client.get("/api/runs/doesnotexist").status_code == 404


def test_webhook_requires_secret_and_signature(monkeypatch):
    body = json.dumps({"action": "opened"}).encode()
    assert client.post("/webhooks/github", content=body).status_code == 503
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s")
    r = client.post(
        "/webhooks/github",
        content=body,
        headers={"X-Hub-Signature-256": "sha256=bad", "X-GitHub-Event": "pull_request"},
    )
    assert r.status_code == 401


def test_webhook_queues_pull_requests(monkeypatch):
    monkeypatch.setenv("GITHUB_WEBHOOK_SECRET", "s")
    queued = []
    monkeypatch.setattr(api, "submit", lambda req: queued.append(req) or "abc12345")
    pr = {"action": "synchronize", "pull_request": {"html_url": "https://github.com/o/r/pull/1", "draft": False}}
    body = json.dumps(pr).encode()
    r = client.post(
        "/webhooks/github",
        content=body,
        headers={"X-Hub-Signature-256": _sig("s", body), "X-GitHub-Event": "pull_request"},
    )
    assert r.status_code == 202 and r.json()["run_id"] == "abc12345"
    assert queued[0].pr_url.endswith("/pull/1") and queued[0].comment
    body = json.dumps({"zen": "hi"}).encode()
    r = client.post(
        "/webhooks/github", content=body, headers={"X-Hub-Signature-256": _sig("s", body), "X-GitHub-Event": "ping"}
    )
    assert r.json()["status"] == "pong"
