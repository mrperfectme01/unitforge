"""Command line: run UnitForge on a local repo + diff, or on a GitHub pull request."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import uuid
from pathlib import Path

from . import graph, report
from .diff import fetch_pr_diff, parse_pr_url


def checkout_pr(url: str) -> Path:
    owner, repo, num = parse_pr_url(url)
    dst = Path(tempfile.mkdtemp(prefix="uf_pr_")) / repo
    subprocess.run(["git", "clone", "--depth", "50", f"https://github.com/{owner}/{repo}.git", str(dst)], check=True)
    subprocess.run(["git", "fetch", "origin", f"pull/{num}/head:uf-pr"], cwd=dst, check=True)
    subprocess.run(["git", "checkout", "uf-pr"], cwd=dst, check=True)
    return dst


def execute(repo: Path, diff: str, max_attempts: int = 3) -> dict:
    run_id = uuid.uuid4().hex[:8]
    state = graph.run(repo, diff, run_id, max_attempts=max_attempts)
    summary = report.summarize(state)
    report.save(summary)
    return summary


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="unitforge")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="generate tests for a change")
    r.add_argument("--repo", type=Path, help="local repo checked out at the PR head")
    r.add_argument("--diff", type=Path, help="unified diff of the change")
    r.add_argument("--pr", help="GitHub pull-request URL (clones the head and fetches the diff)")
    r.add_argument("--max-attempts", type=int, default=3)
    a = ap.parse_args(argv)
    if a.pr:
        repo, diff = checkout_pr(a.pr), fetch_pr_diff(a.pr)
    else:
        repo, diff = a.repo, a.diff.read_text(encoding="utf-8")
    s = execute(repo, diff, a.max_attempts)
    for line in s["log"]:
        print(f"[{line['agent']:>12}] {line['msg']}")
    print(json.dumps(s["metrics"], indent=2))
    print(f"report: {report.RUNS / s['run_id'] / 'report.html'}")


if __name__ == "__main__":
    main()
