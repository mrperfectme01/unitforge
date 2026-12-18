import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
EXAMPLE = ROOT / "examples" / "shop"


@pytest.fixture(autouse=True)
def offline_env(monkeypatch, tmp_path):
    monkeypatch.setenv("UNITFORGE_OFFLINE", "1")
    monkeypatch.setenv("UNITFORGE_RUNS_DIR", str(tmp_path / "runs"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("UNITFORGE_SANDBOX", "local")


@pytest.fixture
def tiny_repo(tmp_path):
    """A one-module repo with a single existing test."""
    repo = tmp_path / "tiny"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "calc.py").write_text(
        "def clamp(x: int, hi: int = 10) -> int:\n    if x > hi:\n        return hi\n    return x\n"
    )
    (repo / "tests").mkdir()
    (repo / "tests" / "test_calc.py").write_text(
        "from pkg.calc import clamp\n\ndef test_small():\n    assert clamp(3) == 3\n"
    )
    return repo


def write(p: Path, text: str) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


os.environ.setdefault("UNITFORGE_WORKERS", "2")
