"""Pick benchmark PRs by fixed rules, so the set is not hand-picked.

Rules: merged PRs (newest first) from zero-dependency pure-Python libraries that
  * change 1-3 non-test .py files under the package,
  * add 5-150 lines to those files,
  * add or change at least one public function or method (a `def` on an added line).
Up to PER_REPO PRs per repository, from the newest 2 x 100 closed PRs. Writes benchmarks/prs.json.
"""

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

REPOS = [
    "more-itertools/more-itertools",
    "pytoolz/toolz",
    "mahmoud/boltons",
    "python-humanize/humanize",
    "hukkin/tomli",
    "python-validators/validators",
    "pypa/packaging",
    "python-semver/python-semver",
    "pytest-dev/pluggy",
    "pallets/itsdangerous",
    "carpedm20/emoji",
    "jd/tenacity",
]
PER_REPO = 3
PAGES = 2
TEST_RE = re.compile(r"(^|/)(tests?|testing)/|(^|/)test_[^/]*\.py$|_test\.py$|conftest\.py$")


def get(url: str):
    req = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "unitforge-bench"}
    )
    if os.getenv("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read())


def main() -> None:
    picked = []
    for repo in REPOS:
        n = 0
        prs = [
            pr
            for page in range(1, PAGES + 1)
            for pr in get(
                f"https://api.github.com/repos/{repo}/pulls?state=closed&per_page=100&sort=created&direction=desc&page={page}"
            )
        ]
        for pr in prs:
            if not pr.get("merged_at") or n >= PER_REPO:
                continue
            files = get(f"https://api.github.com/repos/{repo}/pulls/{pr['number']}/files?per_page=100")
            src = [
                f
                for f in files
                if f["filename"].endswith(".py")
                and not TEST_RE.search(f["filename"])
                and not f["filename"].startswith(("docs/", "benchmarks/", "scripts/", "setup.py"))
            ]
            added = sum(f["additions"] for f in src)
            defs = any(re.search(r"^\+\s*def [a-zA-Z]", f.get("patch", ""), re.M) for f in src)
            if 1 <= len(src) <= 3 and 5 <= added <= 150 and defs:
                picked.append(
                    {
                        "repo": repo,
                        "number": pr["number"],
                        "url": pr["html_url"],
                        "title": pr["title"],
                        "merged_at": pr["merged_at"],
                        "files": [f["filename"] for f in src],
                        "added": added,
                    }
                )
                n += 1
                print(f"{repo}#{pr['number']}: {pr['title']} ({added} added)", file=sys.stderr)
    out = Path(__file__).with_name("prs.json")
    out.write_text(json.dumps({"rules": __doc__.strip(), "prs": picked}, indent=2) + "\n", encoding="utf-8")
    print(f"{len(picked)} PRs -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
