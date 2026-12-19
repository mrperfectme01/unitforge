# Architecture

![agent graph](agent-graph.png)

UnitForge is a LangGraph `StateGraph` ([graph.py](../unitforge/graph.py)). Every node is one agent role. They share
a typed state, and each node's wall time is recorded in `state.timings`.

| Node | Input → output | Notes |
|---|---|---|
| **planner** | diff, repo → changed lines, targets | Copies the repo into a throw-away sandbox dir and installs it, with its declared test dependencies, into a per-run virtualenv ([ADR 0005](adr/0005-per-run-test-environment.md)). Picks public functions and methods whose body overlaps an added line. Test files are excluded and at most 25 targets are kept. Scans the diff and the PR title and body for prompt injection. |
| **retriever** | targets → context | AST chunks go into the vector index (pgvector or in-memory). For each target it takes the owner's constructor, then callees, then callers from the call graph, and fills up to *k* with vector neighbours. |
| **writer** | targets + context → test files | Claude (structured JSON output) when credentials exist, otherwise the offline characterization writer. Falls back to offline on any API error. |
| **guard** | test files → test files | Drops generated files that use subprocesses, sockets, `eval`/`exec`, file deletion and similar. |
| **executor** | test files → per-test results | pytest under coverage.py, and javac + the JUnit console launcher under JaCoCo, in the sandbox. A file that produces no results (import or compile error) counts as failing. |
| **repairer** | failures → test files | Claude gets the failing tests and the runner output. The offline writer drops failing tests. Loops back through guard and executor until all pass or `max_attempts` runs out. |
| **scorer** | → metrics | Quarantines still-failing tests. Runs the existing tests alone (baseline), then existing + generated. Runs mutation testing on the changed lines, each mutant against the existing tests that executed its line. |

## Metrics

- **Changed-line coverage**: of the *executable* lines the PR adds (as coverage.py / JaCoCo report them), the
  fraction executed by the tests. *before* = the repo's existing tests, *after* = existing + generated.
- **Mutation score**: on the PR's added lines, the fraction of mutants that make at least one test fail.
  Mutants on lines no test executes count as survivors without being run. Mutants that do not compile are dropped.
  Each mutant runs the generated tests plus the existing test files that executed its line in the baseline
  (coverage.py per-test contexts). Mutants that time out count as killed, as in PIT.
  *before* / *after* as above. Equivalent mutants (same behaviour as the original) cannot be killed and are not
  filtered out, so 100% is not always reachable.
- **Quarantined tests**: tests still failing after the repair budget. They are removed from the final suite and
  reported.

## The offline writer (characterization tests)

With no LLM, UnitForge writes *golden-master* tests: it runs the changed code on chosen inputs and pins the
behaviour it observes.

1. **Inputs**: typed samples per parameter (annotations, else name hints such as `price` or `sku`), plus
   **boundary values** `c-1, c, c+1` for every constant the parameter is compared with (`percent > 90` → 89, 90,
   91), plus one call that **uses the defaults**.
2. **State**: methods run on a fresh object built with sampled constructor arguments, alone and after one setup call
   of a sibling method (e.g. `add` before `remove`). Setup arguments are reused for parameters with the same name.
3. **Probe**: everything runs in the sandbox, twice. Outcomes that differ between the two runs are dropped as
   nondeterministic.
4. **Selection** (up to 12 per unit): one test per outcome kind (each exception type, normal return), then
   boundary cases, then round-robin over which parameter varied, preferring outcomes not yet covered.
5. **Assertions**: return values (`pytest.approx` for floats), raised exceptions, and the object state
   `vars(obj)` afterwards. For Java: `assertEquals` / `assertTrue` / `assertThrows` by return type.

Limitation: characterization tests pin *current* behaviour. If the PR has a bug, the test pins the bug. That's
why the Claude writer is the primary path and the offline writer is the floor: deterministic, free, and useful for
regression protection.

## Sandbox

Every command goes through `sandbox.run_cmd`: the dependency install, the writer's probes, test runs, coverage,
mutants, javac and java. Secrets are always stripped from the environment. Python code runs in a per-run
virtualenv (`.uf_venv`) holding the repo and its declared test dependencies; installing them is the only step
that gets a network. With `UNITFORGE_SANDBOX=docker` the command runs in
`Dockerfile.sandbox` with no network, a read-only root, no capabilities and resource limits. See
[SECURITY.md](../SECURITY.md).

## Data

- `runs/<id>/report.json | report.md | report.html | tests/`: one directory per run.
- pgvector table `code_chunks(ns, id, path, qualname, code, embedding vector(512))`, namespaced per run.
