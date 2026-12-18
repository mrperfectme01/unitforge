"""Command line.

unitforge run --repo PATH --diff FILE        a repo checked out at the change + its diff
unitforge run --repo PATH --base main        diff the working tree against a branch
unitforge run --pr URL [--comment]           a GitHub pull request (optionally comment the summary)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from pathlib import Path

from . import __version__, graph, report
from .diff import local_diff


def execute(
    repo: Path,
    diff: str,
    max_attempts: int | None = None,
    source: str = "",
    pr_text: str = "",
    run_id: str | None = None,
) -> dict:
    run_id = run_id or uuid.uuid4().hex[:8]
    state = graph.run(repo, diff, run_id, max_attempts=max_attempts, pr_text=pr_text)
    summary = report.summarize(state, source=source)
    report.save(summary)
    return summary


def run_pr(url: str, max_attempts: int | None = None, comment: bool = False, run_id: str | None = None) -> dict:
    from . import github

    info = github.pr_info(url)
    repo = github.checkout_pr(url)
    diff = github.fetch_pr_diff(url)
    s = execute(
        repo,
        diff,
        max_attempts,
        source=url,
        pr_text=f"{info.get('title', '')}\n{info.get('body') or ''}",
        run_id=run_id,
    )
    if comment:
        s["comment_url"] = github.upsert_comment(url, github.summary_markdown(s))
    return s


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="unitforge", description="Agentic unit-test generation for pull requests")
    ap.add_argument("--version", action="version", version=f"unitforge {__version__}")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="generate, run and score tests for a change")
    src = r.add_mutually_exclusive_group(required=True)
    src.add_argument("--diff", type=Path, help="unified diff of the change (with --repo)")
    src.add_argument("--base", help="diff the --repo working tree against this branch / commit")
    src.add_argument("--pr", help="GitHub pull-request URL")
    r.add_argument("--repo", type=Path, default=Path("."), help="repository checked out at the change")
    r.add_argument("--max-attempts", type=int)
    r.add_argument("--comment", action="store_true", help="with --pr: post/update the summary comment")
    r.add_argument("--json", action="store_true", help="print the metrics as JSON only")
    r.add_argument("--min-mutation-score", type=float, help="exit 1 if the mutation score is below this (CI gate)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(levelname)s %(message)s")

    if a.pr:
        s = run_pr(a.pr, a.max_attempts, comment=a.comment)
    else:
        diff = a.diff.read_text(encoding="utf-8") if a.diff else local_diff(a.repo, a.base)
        s = execute(a.repo, diff, a.max_attempts, source=str(a.repo))
    if a.json:
        print(json.dumps(s["metrics"], indent=2, default=list))
    else:
        for line in s["log"]:
            print(f"[{line['agent']:>12}] {line.get('seconds', 0):>6.1f}s  {line['msg']}")
        print(
            json.dumps(
                {k: v for k, v in s["metrics"].items() if k not in ("coverage_by_lang",)}, indent=2, default=list
            )
        )
        print(f"report: {report.runs_dir() / s['run_id'] / 'report.html'}")
        if s.get("comment_url"):
            print(f"comment: {s['comment_url']}")
    score = (s["metrics"].get("mutation") or {}).get("score")
    if a.min_mutation_score is not None and (score is None or score < a.min_mutation_score):
        print(f"mutation score {score} is below {a.min_mutation_score}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
