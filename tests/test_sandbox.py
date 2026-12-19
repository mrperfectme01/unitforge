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


def test_docker_wrap_maps_workdir_paths_and_gates_network(monkeypatch, tmp_path):
    monkeypatch.setenv("UNITFORGE_SANDBOX", "docker")
    monkeypatch.setattr(sandbox.shutil, "which", lambda name: "/usr/bin/docker")
    py = str(tmp_path / ".uf_venv" / "bin" / "python")
    cmd = sandbox.wrap([py, "-m", "pip"], tmp_path, network=True)
    assert cmd[-3] == "/w/.uf_venv/bin/python"
    assert cmd[cmd.index("--network") + 1] == "bridge"
    assert sandbox.wrap(["x"], tmp_path)[sandbox.wrap(["x"], tmp_path).index("--network") + 1] == "none"


def test_install_network_env_drops_repo_from_path(tmp_path):
    assert "PYTHONPATH" in sandbox.env_for(tmp_path)
    assert "PYTHONPATH" not in sandbox.env_for(tmp_path, pythonpath=False)


def test_install_plan_reads_packaging_metadata(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\n'
        '[project]\nname = "x"\n'
        '[project.optional-dependencies]\ntests = ["freezegun"]\ndocs = ["sphinx"]\n'
        '[dependency-groups]\nlint = ["ruff"]\ntest = ["pytest", {include-group = "lint"}]\n',
        encoding="utf-8",
    )
    (tmp_path / "requirements").mkdir()
    (tmp_path / "requirements" / "test.txt").write_text("hypothesis\n", encoding="utf-8")
    plan = sandbox.install_plan(tmp_path)
    assert plan == {
        "project": ".",
        "extras": ["tests"],
        "requirements": ["pytest", "ruff"],
        "files": ["requirements/test.txt"],
    }
    assert sandbox._pip_args(plan) == ["-e", ".[tests]", "pytest", "ruff", "-r", "requirements/test.txt"]


def test_install_plan_setup_cfg_extras_and_plain_dirs(tmp_path):
    assert sandbox._pip_args(sandbox.install_plan(tmp_path)) == []  # nothing declared: nothing installed
    (tmp_path / "setup.cfg").write_text("[options.extras_require]\ntesting = pytest\n", encoding="utf-8")
    assert sandbox._pip_args(sandbox.install_plan(tmp_path)) == ["-e", ".[testing]"]


def test_install_plan_uses_dev_group_only_as_last_resort(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[dependency-groups]\ndev = ["sphinx", "pytest"]\n', encoding="utf-8"
    )
    assert sandbox.install_plan(tmp_path)["requirements"] == ["sphinx", "pytest"]
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\n[project.optional-dependencies]\ntest = ["pytest"]\n'
        '[dependency-groups]\ndev = ["sphinx"]\n',
        encoding="utf-8",
    )
    assert sandbox.install_plan(tmp_path)["requirements"] == []  # the test extra is enough


def test_python_exe_falls_back_without_venv(tmp_path):
    assert sandbox.python_exe(tmp_path) == sys.executable


def test_files_for_contexts():
    files = ["tests/test_a.py", "tests/unit/test_b.py", "uf_tests/test_uf_c.py"]
    ctx = ["tests.test_a.TestA.test_x", "test_b.test_y", "uf_tests.test_uf_c.test_z", "nomatch.test_q"]
    assert sandbox.files_for_contexts(ctx, files) == sorted(files)
    assert sandbox.files_for_contexts([""], files) == [sandbox.IMPORT_TIME]


def test_run_python_records_which_tests_reach_each_line(tiny_repo):
    wd = sandbox.copy_repo(tiny_repo)
    base = sandbox.run_python(wd, {}, {"pkg/calc.py": {2, 3, 4}}, generated=False)
    lt = base["line_tests"]["pkg/calc.py"]
    assert lt[2] == lt[4] == ["tests/test_calc.py"]
    assert 3 not in lt  # no existing test takes the x > hi branch
