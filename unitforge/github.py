"""GitHub integration: PR checkout and metadata, webhook signatures, and the PR summary comment."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from .config import settings

API = "https://api.github.com"
PR_RE = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)")
COMMENT_MARKER = "<!-- unitforge-report -->"


def parse_pr_url(url: str) -> tuple[str, str, int]:
    m = PR_RE.search(url)
    if not m:
        raise ValueError(f"not a GitHub pull-request URL: {url}")
    return m.group(1), m.group(2), int(m.group(3))


def _request(method: str, url: str, body: dict | None = None, accept: str = "application/vnd.github+json") -> bytes:
    req = urllib.request.Request(
        url,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Accept": accept, "User-Agent": "unitforge", "X-GitHub-Api-Version": "2022-11-28"},
    )
    token = settings().github_token
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def pr_info(url: str) -> dict:
    owner, repo, num = parse_pr_url(url)
    return json.loads(_request("GET", f"{API}/repos/{owner}/{repo}/pulls/{num}"))


def fetch_pr_diff(url: str) -> str:
    owner, repo, num = parse_pr_url(url)
    return _request("GET", f"{API}/repos/{owner}/{repo}/pulls/{num}", accept="application/vnd.github.diff").decode(
        "utf-8", errors="replace"
    )


def checkout_pr(url: str, dest: Path | None = None) -> Path:
    """Shallow-clone the base repo and check out the PR head (works for PRs from forks too)."""
    owner, repo, num = parse_pr_url(url)
    dst = (dest or Path(tempfile.mkdtemp(prefix="uf_pr_"))) / repo

    def run(*args: str) -> None:
        subprocess.run(
            ["git", *args], cwd=dst if dst.exists() else None, check=True, capture_output=True, text=True, timeout=600
        )

    run("clone", "--quiet", "--filter=blob:none", "--no-checkout", f"https://github.com/{owner}/{repo}.git", str(dst))
    run("fetch", "--quiet", "origin", f"pull/{num}/head:uf-pr")
    run("checkout", "--quiet", "uf-pr")
    return dst


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Check GitHub's X-Hub-Signature-256 header (HMAC-SHA256 of the raw body)."""
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header)


def _pct(v) -> str:
    return "n/a" if v is None else f"{v * 100:.0f}%"


def summary_markdown(s: dict, report_url: str | None = None) -> str:
    m = s["metrics"]
    mut = m.get("mutation") or {}
    lines = [
        COMMENT_MARKER,
        "### 🧪 UnitForge",
        "",
        "| | |",
        "|---|---|",
        f"| Changed units | {m['changed_units']} |",
        f"| Generated tests passing | {m['passing_tests']}/{m['generated_tests']}"
        + (f" ({m['quarantined_tests']} quarantined)" if m.get("quarantined_tests") else "")
        + " |",
        f"| Changed-line coverage | {_pct(m['changed_line_coverage_before'])} → "
        f"{_pct(m['changed_line_coverage_after'])} |",
        f"| Mutation score (existing → with generated) | {_pct(mut.get('score_before'))} → {_pct(mut.get('score'))}"
        f" ({mut.get('killed', 0)}/{mut.get('total', 0)} killed) |",
        f"| Writer | `{m.get('writer')}` |",
    ]
    if s.get("guardrail_findings"):
        lines += [
            "",
            f"⚠️ **Prompt-injection guardrail** flagged {len(s['guardrail_findings'])} line(s) in this PR; "
            "they were removed from the model's input.",
        ]
    surv = mut.get("survivors", [])[:8]
    if surv:
        lines += [
            "",
            "<details><summary>Surviving mutants (behaviour no test pins down)</summary>",
            "",
            *[f"- `{x}`" for x in surv],
            "",
            "</details>",
        ]
    if s.get("tests"):
        lines += ["", "<details><summary>Generated tests</summary>", ""]
        for name, code in s["tests"].items():
            lang = "java" if name.endswith(".java") else "python"
            lines += [f"**{name}**", f"```{lang}", code.strip()[:6000], "```", ""]
        lines.append("</details>")
    if report_url:
        lines += ["", f"[Full report]({report_url})"]
    return "\n".join(lines)


def upsert_comment(pr_url: str, body: str) -> str:
    """Create the UnitForge comment, or update it in place on later runs (one comment per PR)."""
    owner, repo, num = parse_pr_url(pr_url)
    comments = json.loads(_request("GET", f"{API}/repos/{owner}/{repo}/issues/{num}/comments?per_page=100"))
    mine = next((c for c in comments if COMMENT_MARKER in (c.get("body") or "")), None)
    if mine:
        res = _request("PATCH", f"{API}/repos/{owner}/{repo}/issues/comments/{mine['id']}", {"body": body})
    else:
        res = _request("POST", f"{API}/repos/{owner}/{repo}/issues/{num}/comments", {"body": body})
    return json.loads(res)["html_url"]
