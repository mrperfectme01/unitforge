"""Run generated tests in an isolated copy of the repo.

Default: a temp-dir copy and a subprocess. With UNITFORGE_SANDBOX=docker the same command runs in
the `unitforge-sandbox` image with --network none, a read-only root and CPU/memory limits.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

IGNORE = shutil.ignore_patterns(".git", ".venv", "venv", "__pycache__", "*.pyc", "node_modules", "target", "build")
JUNIT_VERSION = "1.11.4"
JUNIT_JAR = Path.home() / ".unitforge" / f"junit-platform-console-standalone-{JUNIT_VERSION}.jar"
JUNIT_URL = ("https://repo1.maven.org/maven2/org/junit/platform/junit-platform-console-standalone/"
             f"{JUNIT_VERSION}/junit-platform-console-standalone-{JUNIT_VERSION}.jar")


def copy_repo(repo: Path) -> Path:
    dst = Path(tempfile.mkdtemp(prefix="uf_"))
    shutil.copytree(repo, dst / "repo", ignore=IGNORE)
    return dst / "repo"


def _docker_wrap(cmd: list[str], workdir: Path) -> list[str]:
    if os.getenv("UNITFORGE_SANDBOX") == "docker" and shutil.which("docker"):
        inner = ["python" if c == sys.executable else c for c in cmd]
        return ["docker", "run", "--rm", "--network", "none", "--cpus", "1", "--memory", "512m",
                "-v", f"{workdir}:/w", "-w", "/w", "-e", "PYTHONPATH=/w:/w/src",
                "unitforge-sandbox", *inner]
    return cmd


def _env(workdir: Path) -> dict:
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env["PYTHONPATH"] = os.pathsep.join([str(workdir), str(workdir / "src")])
    return env


def existing_python_tests(workdir: Path) -> list[str]:
    return sorted(p.relative_to(workdir).as_posix() for p in workdir.rglob("test_*.py")
                  if "uf_tests" not in p.parts)


def _parse_junit(xml_path: Path) -> list[dict]:
    if not xml_path.exists():
        return []
    cases = []
    for tc in ET.parse(xml_path).getroot().iter("testcase"):
        fail = tc.find("failure")
        if fail is None:
            fail = tc.find("error")
        cases.append({"file": tc.get("classname", "").split(".")[-1], "name": tc.get("name"),
                      "ok": fail is None and tc.find("skipped") is None,
                      "message": (fail.get("message") or "")[:300] if fail is not None else ""})
    return cases


def run_python(workdir: Path, tests: dict[str, str], changed: dict[str, set[int]],
               include_existing: bool = True, generated: bool = True) -> dict:
    tdir = workdir / "uf_tests"
    shutil.rmtree(tdir, ignore_errors=True)
    targets = existing_python_tests(workdir) if include_existing else []
    if generated and tests:
        tdir.mkdir()
        for name, code in tests.items():
            (tdir / name).write_text(code, encoding="utf-8")
        targets.append("uf_tests")
    for f in ("uf.xml", ".ufcov", "cov.json"):
        (workdir / f).unlink(missing_ok=True)
    if not targets:
        return {"cases": [], "covered": {p: set() for p in changed}, "executable": {}, "output": ""}
    include = ",".join(changed) or "*"
    cmd = [sys.executable, "-m", "coverage", "run", "--data-file=.ufcov", f"--include={include}",
           "-m", "pytest", *targets, "-q", "-p", "no:cacheprovider", "--junitxml=uf.xml", "--rootdir=."]
    proc = subprocess.run(_docker_wrap(cmd, workdir), cwd=workdir, env=_env(workdir),
                          capture_output=True, text=True, timeout=300)
    subprocess.run(_docker_wrap([sys.executable, "-m", "coverage", "json", "--data-file=.ufcov", "-o", "cov.json",
                                 "-q"], workdir), cwd=workdir, env=_env(workdir), capture_output=True)
    covered, executable = {}, {}
    if (workdir / "cov.json").exists():
        data = json.loads((workdir / "cov.json").read_text())["files"]
        for path, lines in changed.items():
            info = next((v for k, v in data.items() if Path(k).as_posix().endswith(path)), None)
            if info:
                ex = set(info["executed_lines"]) | set(info["missing_lines"])
                executable[path] = ex & lines
                covered[path] = set(info["executed_lines"]) & lines
    return {"cases": _parse_junit(workdir / "uf.xml"), "covered": covered, "executable": executable,
            "output": (proc.stdout + proc.stderr)[-8000:]}


def ensure_junit() -> Path | None:
    if JUNIT_JAR.exists():
        return JUNIT_JAR
    try:
        JUNIT_JAR.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(JUNIT_URL, JUNIT_JAR)
        return JUNIT_JAR
    except Exception:
        return None


def run_java(workdir: Path, tests: dict[str, str]) -> dict:
    jar = ensure_junit()
    java_tests = {n: c for n, c in tests.items() if n.endswith(".java")}
    if not java_tests or jar is None or not shutil.which("javac"):
        return {"cases": [], "output": "java toolchain or JUnit unavailable" if java_tests else ""}
    tdir, out, rep = workdir / "uf_java_tests", workdir / "uf_java_out", workdir / "uf_java_reports"
    for d in (tdir, out, rep):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir()
    for n, c in java_tests.items():
        (tdir / n).write_text(c, encoding="utf-8")
    srcs = [str(p) for p in workdir.rglob("*.java") if out not in p.parents]
    comp = subprocess.run(["javac", "-cp", str(jar), "-d", str(out), *srcs], capture_output=True, text=True)
    if comp.returncode != 0:
        cases = [{"file": n, "name": "<compile>", "ok": False, "message": comp.stderr[:300]} for n in java_tests]
        return {"cases": cases, "output": comp.stderr[-8000:]}
    run = subprocess.run(["java", "-jar", str(jar), "execute", "-cp", str(out), "--disable-banner",
                          *[f"--select-class={Path(n).stem}" for n in java_tests], f"--reports-dir={rep}"],
                         capture_output=True, text=True, timeout=300)
    cases = []
    for x in rep.glob("*.xml"):
        for c in _parse_junit(x):
            c["name"] = c["name"].split("(")[0]
            c["file"] = c["file"] + ".java"
            cases.append(c)
    return {"cases": cases, "output": (run.stdout + run.stderr)[-8000:]}
