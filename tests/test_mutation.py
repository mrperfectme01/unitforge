from conftest import write

from unitforge import mutation, sandbox


def test_python_mutant_kinds():
    src = "def f(x):\n    if x > 10 and not x == 3:\n        return x + 1\n    return -x\n"
    descs = {m.desc for m in mutation.python_mutants("f.py", src, {2, 3, 4})}
    assert {
        "Gt -> GtE",
        "Gt -> LtE",
        "And -> Or",
        "Add -> Sub",
        "10 -> 11",
        "not x -> x",
        "-x -> +x",
        "return x -> return None",
    } <= descs


def test_java_mutants_only_touch_code_tokens():
    src = 'class A {\n  int f(int x) {\n    String s = "a < b";\n    return x < 3 ? x + 1 : 0;\n  }\n}\n'
    ms = mutation.java_mutants("A.java", src, {3, 4})
    assert all('"a < b"' in m.source for m in ms)  # string literal untouched
    assert {"< -> <=", "+ -> -", "3 -> 4"} <= {m.desc for m in ms}


def test_run_scores_before_and_after(tiny_repo):
    wd = sandbox.copy_repo(tiny_repo)
    write(
        wd / "uf_tests" / "test_uf_clamp.py",
        "from pkg.calc import clamp\n\ndef test_hi():\n    assert clamp(11) == 10\n\ndef test_edge():\n    assert clamp(10) == 10\n",
    )
    res = mutation.run(wd, {"pkg/calc.py": {2, 3, 4}}, max_mutants=20)
    assert res["total"] > 0
    assert res["score"] > res["score_before"]  # the generated tests kill mutants the existing test misses
    assert res["by_lang"]["python"]["total"] == res["total"]


def test_uncovered_mutants_are_survivors_without_running(tiny_repo):
    wd = sandbox.copy_repo(tiny_repo)
    res = mutation.run(wd, {"pkg/calc.py": {2, 3}}, covered={"pkg/calc.py": set()}, max_mutants=5)
    assert res["killed"] == 0 and all("no coverage" in s for s in res["survivors"])


def test_existing_tests_for_uses_per_line_coverage():
    m = mutation.Mutant("pkg/m.py", 7, "Add -> Sub", "")
    every = ["tests/test_a.py", "tests/test_b.py"]
    assert mutation.existing_tests_for(m, every, None) == every  # no per-test data: whole suite
    assert mutation.existing_tests_for(m, every, {"pkg/m.py": {7: ["tests/test_b.py"]}}) == ["tests/test_b.py"]
    assert mutation.existing_tests_for(m, every, {"pkg/m.py": {}}) == []  # no existing test reaches the line
    assert mutation.existing_tests_for(m, every, {"pkg/m.py": {7: [sandbox.IMPORT_TIME]}}) == every


def test_line_tests_decide_which_existing_tests_run(tiny_repo):
    wd = sandbox.copy_repo(tiny_repo)
    changed = {"pkg/calc.py": {4}}
    base = sandbox.run_python(wd, {}, changed, generated=False)
    write(wd / "uf_tests" / "test_uf_noop.py", "def test_noop():\n    pass\n")
    real = mutation.run(wd, changed, max_mutants=5, line_tests=base["line_tests"])
    assert real["killed_before"] == real["total"] > 0  # test_small reaches line 4 and catches `return None`
    blind = mutation.run(wd, changed, max_mutants=5, line_tests={"pkg/calc.py": {}})
    assert blind["killed_before"] == 0
