"""Parse unified diffs and fetch GitHub pull-request diffs."""
from __future__ import annotations

import os
import re
import urllib.request
from dataclasses import dataclass, field

PR_RE = re.compile(r"github\.com/([^/]+)/([^/]+)/pull/(\d+)")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


@dataclass
class FileChange:
    path: str
    added_lines: set[int] = field(default_factory=set)
    added_text: list[str] = field(default_factory=list)

    @property
    def lang(self) -> str | None:
        if self.path.endswith(".py"):
            return "python"
        if self.path.endswith(".java"):
            return "java"
        return None


def parse_unified_diff(text: str) -> list[FileChange]:
    """Return the files a diff touches with the new-side line numbers it adds."""
    changes: list[FileChange] = []
    current: FileChange | None = None
    new_line = 0
    for raw in text.splitlines():
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            if path == "/dev/null":
                current = None
                continue
            path = path[2:] if path.startswith("b/") else path
            current = FileChange(path=path)
            changes.append(current)
            continue
        if raw.startswith("--- ") or raw.startswith("diff --git"):
            continue
        m = HUNK_RE.match(raw)
        if m:
            new_line = int(m.group(1))
            continue
        if current is None or not raw:
            if raw == "" and current is not None:
                new_line += 1
            continue
        tag = raw[0]
        if tag == "+":
            current.added_lines.add(new_line)
            current.added_text.append(raw[1:])
            new_line += 1
        elif tag == " ":
            new_line += 1
        # '-' lines do not advance the new-side counter; '\' is "no newline" marker
    return [c for c in changes if c.added_lines]


def parse_pr_url(url: str) -> tuple[str, str, int]:
    m = PR_RE.search(url)
    if not m:
        raise ValueError(f"not a GitHub pull-request URL: {url}")
    return m.group(1), m.group(2), int(m.group(3))


def fetch_pr_diff(url: str) -> str:
    owner, repo, num = parse_pr_url(url)
    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repo}/pulls/{num}",
        headers={"Accept": "application/vnd.github.diff", "User-Agent": "unitforge"},
    )
    token = os.getenv("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")
