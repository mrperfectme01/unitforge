# ADR 0005: Install the repo into a per-run virtualenv; pick tests per mutant from per-test coverage

**Status:** accepted

**Context.** The first run of the real-PR benchmark gave numbers that could not be trusted:

- The repos' own tests ran in UnitForge's environment, without their test dependencies (`hypothesis`,
  `pretend`, `typeguard`, `freezegun`, ...). In 8 of 33 PRs the existing suite collected but no test passed, so
  every *before* number was meaningless.
- Packages that generate files at build time (`hatch-vcs` writes `_version.py`) could not even be imported,
  so the writer had nothing to probe.
- Existing tests were matched to changed files by searching test files for the module's name. tomli's tests
  import the package under an alias (`import tomli as tomllib`), so no test matched and the existing suite was
  never run against a mutant: 0% before, where the real figure is 52%.

**Decision.**

1. Before anything runs, the planner creates `.uf_venv` in the work copy and pip-installs the project (editable,
   with its `test` / `tests` / `testing` extras), its PEP 735 test dependency group and any test requirements
   file. All of this is read from packaging metadata; no repo code is imported to decide it. A catch-all `dev`
   group is used only when nothing test-specific exists. Installation is the only step with a network, the
   repo is kept off `PYTHONPATH` during it, and secrets are stripped as for every command. Locally the venv sees
   UnitForge's site-packages through a `.pth` appended after its own, so pytest and coverage are always present
   while the repo's pins win. In Docker the venv is built inside the sandbox image.
2. The baseline run records coverage.py `test_function` contexts, which say which test executed each changed
   line. A mutant is run against exactly the existing test files that executed its line, as PIT and mutmut do.
   Lines that ran only at import time, or a baseline without contexts, fall back to the whole suite.
3. A repo's full suite gets its own timeout (`UNITFORGE_SUITE_TIMEOUT`, 900 s); probes and single mutants keep
   the shorter `UNITFORGE_TEST_TIMEOUT`.

**Consequences.** Before / after numbers on real repos now reflect the repo's own suite. A run costs an install
(typically 15–40 s with a warm pip cache), and installing runs the project's build backend, which is the same
trust decision as running its tests. Installation is best effort: a failure is recorded in the report's
`test_env` and the run continues.
