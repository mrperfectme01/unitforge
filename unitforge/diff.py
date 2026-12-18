"""Unified-diff parsing.

Only the new side matters: for each changed file we keep the line numbers the change adds, which is
what UnitForge targets and measures. Deleted files, binary files and pure renames add no lines and
are dropped.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

HUNK_RE = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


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


def _strip_prefix(path: str) -> str:
    path = path.split("\t")[0].strip().strip('"')
    return path[2:] if path[:2] in ("a/", "b/") else path


def parse_unified_diff(text: str) -> list[FileChange]:
    """Return changed files with the new-side line numbers each one adds."""
    changes: list[FileChange] = []
    current: FileChange | None = None
    new_line = old_left = new_left = 0
    for raw in text.splitlines():
        if old_left > 0 or new_left > 0:  # inside a hunk: the header told us how long it is
            tag = raw[:1]
            if tag == "\\":  # "\ No newline at end of file"
                continue
            if tag == "+":
                if current is not None:
                    current.added_lines.add(new_line)
                    current.added_text.append(raw[1:])
                new_line += 1
                new_left -= 1
            elif tag == "-":
                old_left -= 1
            else:  # context; some tools strip the space of blank lines
                new_line += 1
                new_left -= 1
                old_left -= 1
            continue
        if raw.startswith("+++ "):
            path = raw[4:]
            current = None if path.strip() == "/dev/null" else FileChange(path=_strip_prefix(path))
            if current:
                changes.append(current)
            continue
        m = HUNK_RE.match(raw)
        if m:
            old_left = int(m.group(1)) if m.group(1) is not None else 1
            new_line = int(m.group(2))
            new_left = int(m.group(3)) if m.group(3) is not None else 1
    return [c for c in changes if c.added_lines]


def local_diff(repo: Path, base: str) -> str:
    """Diff of the working tree against the merge base with `base` (what a PR from this branch would show)."""
    merge_base = subprocess.run(
        ["git", "merge-base", base, "HEAD"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    return subprocess.run(
        ["git", "diff", "--no-color", "--unified=3", merge_base], cwd=repo, capture_output=True, text=True, check=True
    ).stdout
