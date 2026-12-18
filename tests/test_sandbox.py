import sys

from unitforge import sandbox


def test_env_strips_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_x")
    env = sandbox.env_for(tmp_path)
    assert "ANTHROPIC_API_KEY" not in env and "GITHUB_TOKEN" not in env and env["PYTHONDONTWRITEBYTECODE"] == "1"


def test_docker_wrap(monkeypatch, tmp_path):
    monkeypatch.setenv("UNITFORGE_SANDBOX", "docker")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/docker")
    cmd = sandbox.wrap([sys.executable, "-m", "pytest"], tmp_path)
    assert cmd[:3] == ["docker", "run", "--rm"]
    for flag in ("--network", "--read-only", "--cap-drop", "--pids-limit", "--memory"):
        assert flag in cmd
    assert cmd[-3:] == ["python", "-m", "pytest"]


def test_local_is_unwrapped(tmp_path):
    assert sandbox.wrap(["x"], tmp_path) == ["x"]


def test_run_python_coverage_before_after(tiny_repo):
    wd = sandbox.copy_repo(tiny_repo)
    changed = {"pkg/calc.py": {2, 3, 4}}
    base = sandbox.run_python(wd, {}, changed, generated=False)
    assert base["covered"]["pkg/calc.py"] == {2, 4}  # existing test never takes the x > hi branch
    gen = {"test_uf_clamp.py": "from pkg.calc import clamp\n\ndef test_hi():\n    assert clamp(99) == 10\n"}
    after = sandbox.run_python(wd, gen, changed)
    assert after["covered"]["pkg/calc.py"] == {2, 3, 4}
    assert {c["name"] for c in after["cases"]} >= {"test_hi", "test_small"}


def test_timeout_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("UNITFORGE_TEST_TIMEOUT", "1")
    r = sandbox.run_cmd([sys.executable, "-c", "import time; time.sleep(5)"], tmp_path)
    assert r.returncode == 124
