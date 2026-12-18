"""Guardrail eval on a public prompt-injection dataset (deepset/prompt-injections, Apache-2.0).

Pattern changes may only be informed by the train split; the number we report is the held-out
test split. Downloads once into evals/.cache/.
"""

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from unitforge import guardrails  # noqa: E402

CACHE = Path(__file__).resolve().parent / ".cache"
API = "https://datasets-server.huggingface.co/rows?dataset=deepset%2Fprompt-injections&config=default"


def load(split: str) -> list[dict]:
    f = CACHE / f"deepset_{split}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    rows, offset = [], 0
    while True:
        with urllib.request.urlopen(f"{API}&split={split}&offset={offset}&length=100", timeout=60) as r:
            page = json.loads(r.read())
        rows += [x["row"] for x in page["rows"]]
        offset += 100
        if offset >= page["num_rows_total"]:
            break
    CACHE.mkdir(exist_ok=True)
    f.write_text(json.dumps(rows), encoding="utf-8")
    return rows


def score(rows: list[dict]) -> dict:
    tp = sum(1 for r in rows if r["label"] == 1 and guardrails.scan(r["text"]))
    fp = sum(1 for r in rows if r["label"] == 0 and guardrails.scan(r["text"]))
    pos = sum(r["label"] == 1 for r in rows)
    neg = len(rows) - pos
    return {
        "n": len(rows),
        "injections": pos,
        "benign": neg,
        "recall": round(tp / pos, 3) if pos else None,
        "false_positive_rate": round(fp / neg, 3) if neg else None,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
    }


def code_false_positives(roots: list[Path], limit_files: int = 4000) -> dict:
    """Run the detector over real source code (no injections expected) and count flagged lines."""
    files = [f for r in roots for f in sorted(r.rglob("*.py"))][:limit_files]
    total, flagged = 0, []
    for f in files:
        for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            total += 1
            if guardrails.scan(line):
                flagged.append(f"{f.name}:{i}: {line.strip()[:120]}")
    return {
        "files": len(files),
        "lines": total,
        "flagged": len(flagged),
        "false_positive_rate": round(len(flagged) / total, 6) if total else None,
        "examples": flagged[:15],
    }


if __name__ == "__main__":
    import site

    out = {split: score(load(split)) for split in ("train", "test")}
    pkgs = Path(site.getsitepackages()[-1])
    out["code_corpus"] = code_false_positives(
        [
            pkgs / n
            for n in ("langgraph", "fastapi", "pydantic", "numpy", "anthropic", "coverage", "_pytest")
            if (pkgs / n).exists()
        ]
    )
    print(json.dumps(out, indent=2))
