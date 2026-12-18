"""Isolated execution of untrusted code (the PR's code and the generated tests).

Every command, including the writer's behaviour probes, goes through `run_cmd` on a throw-away copy
of the repo. With UNITFORGE_SANDBOX=docker it runs inside the sandbox image with no network, a
read-only root filesystem, no capabilities and CPU / memory / PID limits.
Python: pytest under coverage.py. Java: javac + JUnit Platform console launcher under the JaCoCo agent.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

from defusedxml import ElementTree as ET  # reports are written by untrusted code

from .config import settings

log = logging.getLogger(__name__)

IGNORE = shutil.ignore_patterns(
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    "*.pyc",
    "node_modules",
    "target",
    "build",
    ".mypy_cache",
    ".pytest_cache",
    "uf_*",
    ".uf*",
)
TOOLS_DIR = Path(os.getenv("UNITFORGE_TOOLS_DIR", Path.home() / ".unitforge"))
MAVEN = "https://repo1.maven.org/maven2"
TOOLS = {
    "junit.jar": f"{MAVEN}/org/junit/platform/junit-platform-console-standalone/1.11.4/"
    "junit-platform-console-standalone-1.11.4.jar",
    "jacocoagent.jar": f"{MAVEN}/org/jacoco/org.jacoco.agent/0.8.12/org.jacoco.agent-0.8.12-runtime.jar",
    "jacococli.jar": f"{MAVEN}/org/jacoco/org.jacoco.cli/0.8.12/org.jacoco.cli-0.8.12-nodeps.jar",
}
GENERATED_PY_DIR = "uf_tests"
GENERATED_JAVA_DIR = "uf_java_tests"


# ----------------------------------------------------------------------------- plumbing
def copy_repo(repo: Path) -> Path:
    dst = Path(tempfile.mkdtemp(prefix="uf_")) / "repo"
    shutil.copytree(repo, dst, ignore=IGNORE)
    return dst


def docker_enabled() -> bool:
    return settings().sandbox == "docker" and shutil.which("docker") is not None


def wrap(cmd: list[str], workdir: Path, stdin: bool = False) -> list[str]:
    if not docker_enabled():
        return cmd
    inner = ["python" if c == sys.executable else c for c in cmd]
    # run as the host user on POSIX so files the container writes into the mount stay writable
    user: list[str] = []
    if sys.platform != "win32":
        user = ["--user", f"{os.getuid()}:{os.getgid()}"]
    return [
        "docker",
        "run",
        "--rm",
        *(["-i"] if stdin else []),
        "--network",
        "none",
        "--read-only",
        "--tmpfs",
        "/tmp",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "256",
        "--cpus",
        "1",
        "--memory",
        "1g",
        *user,
        "-v",
        f"{workdir.resolve()}:/w",
        "-w",
        "/w",
        "-e",
        "HOME=/tmp",
        "-e",
        "PYTHONDONTWRITEBYTECODE=1",
        "-e",
        "PYTHONPATH=/w:/w/src",
        settings().sandbox_image,
        *inner,
    ]


def env_for(workdir: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not re.search(r"TOKEN|SECRET|KEY|PASSWORD", k)}
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=os.pathsep.join([str(workdir), str(workdir / "src")]))
    return env


def run_cmd(
    cmd: list[str], workdir: Path, timeout: int | None = None, input: str | None = None
) -> subprocess.CompletedProcess:
    """Run a command in the sandbox. Secrets are stripped from the environment either way."""
    try:
        return subprocess.run(
            wrap(cmd, workdir, stdin=input is not None),
            cwd=workdir,
            env=env_for(workdir),
            input=input,
            stdin=None if input is not None else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout or settings().test_timeout,
        )
    except subprocess.TimeoutExpired as e:
        return subprocess.CompletedProcess(cmd, 124, e.stdout or "", f"timeout after {e.timeout}s")


def _parse_junit(xml_path: Path) -> list[dict]:
    if not xml_path.exists():
        return []
    cases = []
    for tc in ET.parse(xml_path).getroot().iter("testcase"):
        fail = tc.find("failure")
        if fail is None:
            fail = tc.find("error")
        cases.append(
            {
                "file": tc.get("classname", "").split(".")[-1],
                "name": tc.get("name", ""),
                "ok": fail is None and tc.find("skipped") is None,
                "message": (fail.get("message") or "")[:300] if fail is not None else "",
            }
        )
    return cases


# ----------------------------------------------------------------------------- python
def existing_python_tests(workdir: Path) -> list[str]:
    return sorted(
        p.relative_to(workdir).as_posix()
        for p in workdir.rglob("test_*.py")
        if not ({GENERATED_PY_DIR, ".venv", "node_modules"} & set(p.relative_to(workdir).parts))
    )


def write_python_tests(workdir: Path, tests: dict[str, str]) -> None:
    tdir = workdir / GENERATED_PY_DIR
    shutil.rmtree(tdir, ignore_errors=True)
    py = {k: v for k, v in tests.items() if k.endswith(".py")}
    if py:
        tdir.mkdir()
        for name, code in py.items():
            (tdir / name).write_text(code, encoding="utf-8")


def run_python(
    workdir: Path,
    tests: dict[str, str],
    changed: dict[str, set[int]],
    include_existing: bool = True,
    generated: bool = True,
) -> dict:
    write_python_tests(workdir, tests if generated else {})
    targets = existing_python_tests(workdir) if include_existing else []
    if generated and (workdir / GENERATED_PY_DIR).exists():
        targets.append(GENERATED_PY_DIR)
    for f in ("uf.xml", ".ufcov", "cov.json"):
        (workdir / f).unlink(missing_ok=True)
    empty = {"cases": [], "covered": {p: set() for p in changed}, "executable": {}, "output": ""}
    if not targets or not changed:
        return empty
    include = ",".join(changed)
    proc = run_cmd(
        [
            sys.executable,
            "-m",
            "coverage",
            "run",
            "--data-file=.ufcov",
            f"--include={include}",
            "-m",
            "pytest",
            *targets,
            "-q",
            "-p",
            "no:cacheprovider",
            "--junitxml=uf.xml",
            "--rootdir=.",
            "-o",
            "addopts=",
        ],
        workdir,
    )
    run_cmd([sys.executable, "-m", "coverage", "json", "--data-file=.ufcov", "-o", "cov.json", "-q"], workdir)
    covered: dict[str, set[int]] = {}
    executable: dict[str, set[int]] = {}
    if (workdir / "cov.json").exists():
        data = json.loads((workdir / "cov.json").read_text())["files"]
        for path, lines in changed.items():
            info = next((v for k, v in data.items() if Path(k).as_posix().endswith(path)), None)
            if info:
                executable[path] = (set(info["executed_lines"]) | set(info["missing_lines"])) & lines
                covered[path] = set(info["executed_lines"]) & lines
    return {
        "cases": _parse_junit(workdir / "uf.xml"),
        "covered": covered,
        "executable": executable,
        "output": (proc.stdout + proc.stderr)[-8000:],
    }


# ----------------------------------------------------------------------------- java
def ensure_java_tools(workdir: Path) -> bool:
    """Download JUnit + JaCoCo once into ~/.unitforge and copy them into the sandbox copy."""
    if not (shutil.which("javac") or docker_enabled()):
        return False
    dst = workdir / ".uf_tools"
    dst.mkdir(exist_ok=True)
    for name, url in TOOLS.items():
        cached = TOOLS_DIR / name
        try:
            if not cached.exists():
                TOOLS_DIR.mkdir(parents=True, exist_ok=True)
                urllib.request.urlretrieve(url, cached)
            if not (dst / name).exists():
                shutil.copy(cached, dst / name)
        except OSError as e:
            log.warning("could not fetch %s: %s", name, e)
            return False
    return True


def java_sources(workdir: Path, include_generated: bool = True) -> list[str]:
    out = []
    for p in workdir.rglob("*.java"):
        rel = p.relative_to(workdir)
        if rel.parts[0] in ("uf_java_out", "uf_probe") or (
            rel.parts[0] == GENERATED_JAVA_DIR and not include_generated
        ):
            continue
        out.append(rel.as_posix())
    return sorted(out)


def _is_test_class(src: str) -> bool:
    return "@Test" in src or "@ParameterizedTest" in src


def compile_java(workdir: Path, out: str, sources: list[str]) -> subprocess.CompletedProcess:
    shutil.rmtree(workdir / out, ignore_errors=True)
    (workdir / out).mkdir(parents=True)
    return run_cmd(
        ["javac", "-nowarn", "-encoding", "UTF-8", "-cp", ".uf_tools/junit.jar", "-d", out, *sources], workdir
    )


def _class_name(path: str, src: str) -> str:
    pkg = re.search(r"^\s*package\s+([\w.]+)\s*;", src, re.M)
    return f"{pkg.group(1)}.{Path(path).stem}" if pkg else Path(path).stem


def write_java_tests(workdir: Path, tests: dict[str, str]) -> None:
    tdir = workdir / GENERATED_JAVA_DIR
    shutil.rmtree(tdir, ignore_errors=True)
    java = {k: v for k, v in tests.items() if k.endswith(".java")}
    if java:
        tdir.mkdir()
        for n, c in java.items():
            (tdir / n).write_text(c, encoding="utf-8")


def run_java(
    workdir: Path, tests: dict[str, str], changed: dict[str, set[int]], generated: bool = True, coverage: bool = True
) -> dict:
    """Compile the repo + generated tests and run every JUnit test class, optionally under JaCoCo."""
    empty = {"cases": [], "covered": {}, "executable": {}, "output": ""}
    if not changed or not ensure_java_tools(workdir):
        return {**empty, "output": "java toolchain unavailable" if changed else ""}
    write_java_tests(workdir, tests if generated else {})
    sources = java_sources(workdir, include_generated=generated)
    comp = compile_java(workdir, "uf_java_out", sources)
    gen_names = [n for n in tests if n.endswith(".java")] if generated else []
    if comp.returncode != 0:
        cases = [{"file": n, "name": "<compile>", "ok": False, "message": comp.stderr[:500]} for n in gen_names]
        return {**empty, "cases": cases, "output": comp.stderr[-8000:]}
    classes = []
    for s in sources:
        text = (workdir / s).read_text(encoding="utf-8", errors="replace")
        if _is_test_class(text):
            classes.append(_class_name(s, text))
    if not classes:
        return empty
    rep = workdir / "uf_java_reports"
    shutil.rmtree(rep, ignore_errors=True)
    for f in ("jacoco.exec", "jacoco.xml"):
        (workdir / f).unlink(missing_ok=True)
    agent = ["-javaagent:.uf_tools/jacocoagent.jar=destfile=jacoco.exec"] if coverage else []
    run = run_cmd(
        [
            "java",
            *agent,
            "-jar",
            ".uf_tools/junit.jar",
            "execute",
            "-cp",
            "uf_java_out",
            "--disable-banner",
            "--details=none",
            *[f"--select-class={c}" for c in classes],
            "--reports-dir=uf_java_reports",
        ],
        workdir,
    )
    cases = []
    for x in rep.glob("*.xml"):
        for c in _parse_junit(x):
            c["name"] = c["name"].split("(")[0]
            c["file"] = c["file"] + ".java"
            cases.append(c)
    covered, executable = {}, {}
    if coverage and (workdir / "jacoco.exec").exists():
        # line counters come from the class files' debug info, so no --sourcefiles is needed for XML
        run_cmd(
            [
                "java",
                "-jar",
                ".uf_tools/jacococli.jar",
                "report",
                "jacoco.exec",
                "--classfiles",
                "uf_java_out",
                "--xml",
                "jacoco.xml",
                "--quiet",
            ],
            workdir,
        )
        if (workdir / "jacoco.xml").exists():
            root = ET.parse(workdir / "jacoco.xml").getroot()
            for pkg in root.iter("package"):
                for sf in pkg.iter("sourcefile"):
                    suffix = f"{pkg.get('name')}/{sf.get('name')}".lstrip("/")
                    for path, lines in changed.items():
                        if path.endswith(suffix):
                            nr = {int(ln.get("nr")): int(ln.get("ci")) for ln in sf.iter("line")}
                            executable[path] = set(nr) & lines
                            covered[path] = {n for n, ci in nr.items() if ci > 0} & lines
    return {"cases": cases, "covered": covered, "executable": executable, "output": (run.stdout + run.stderr)[-8000:]}
