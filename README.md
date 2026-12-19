# UnitForge

[![ci](https://github.com/mrperfectme01/unitforge/actions/workflows/ci.yml/badge.svg)](https://github.com/mrperfectme01/unitforge/actions/workflows/ci.yml)
[![codeql](https://github.com/mrperfectme01/unitforge/actions/workflows/codeql.yml/badge.svg)](https://github.com/mrperfectme01/unitforge/actions/workflows/codeql.yml)
![python](https://img.shields.io/badge/python-3.11%20|%203.12%20|%203.13-blue)
![license](https://img.shields.io/badge/license-MIT-green)

**Agentic unit-test generation for pull requests.** UnitForge reads a GitHub PR and finds the Python and Java
functions it changed. It retrieves the code those functions depend on (call graph + vector search over AST chunks)
and writes **pytest** and **JUnit 5** tests. It runs them in a sandbox, feeds failures back to the writer, and
reports how much the tests add, measured by **changed-line coverage** and **mutation score**, each before and after.

![UnitForge run report](docs/screenshot.png)

*A recorded run on the example PR (offline writer, no LLM): 59/59 generated tests pass, changed-line coverage
8% → 100%, mutation score 0% → 94% (Python 41/44, Java 4/4). The planted prompt-injection comment was flagged.
Details in [docs/evaluation.md](docs/evaluation.md).*

## How it works

![UnitForge agent graph](docs/agent-graph.png)

A LangGraph state machine with one agent per role ([architecture](docs/architecture.md)):

- **Planner**: parses the diff (exact hunk accounting) and maps added lines to changed functions and methods,
  using `ast` for Python and **tree-sitter** for Java. It scans the diff and the PR text for prompt injection.
- **Retriever**: for each changed unit, takes the owner's constructor, callees and callers from the call graph,
  then the most similar chunks from a **pgvector** index (in-memory locally).
- **Writer**: **Claude Opus 5.5** with schema-constrained JSON output and a cached system prompt, or a
  deterministic **offline writer**. The offline writer probes the code with boundary values taken from its own
  comparisons, calls with defaults, and setup calls for stateful objects. It runs every probe twice to drop flaky
  behaviour, then pins what it observes.
- **Guard**: rejects generated tests that touch the shell, network or filesystem.
- **Executor**: runs pytest + coverage.py and javac + JUnit + JaCoCo in a **sandbox**. In Docker mode that means
  no network, a read-only root, no capabilities and resource limits. Secrets are always stripped.
- **Repairer**: feeds failures back to the writer until the tests pass or the attempt budget runs out. Tests that
  still fail are quarantined.
- **Scorer**: changed-line coverage, and mutation testing on the changed lines (AST / tree-sitter mutants, parallel
  workers), each for the existing tests alone vs. existing + generated.

## Quick start

```bash
git clone https://github.com/mrperfectme01/unitforge && cd unitforge
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt                          # needs a JDK on PATH for the Java parts

# the example PR (Python + Java), offline writer
UNITFORGE_OFFLINE=1 python -m unitforge run --repo examples/shop --diff examples/shop.diff

# any public GitHub PR; --comment posts / updates a summary comment (needs GITHUB_TOKEN)
python -m unitforge run --pr https://github.com/<owner>/<repo>/pull/<n>

# your branch against main, failing below a mutation score (a CI quality gate)
python -m unitforge run --repo . --base main --min-mutation-score 0.6
```

To use Claude as the writer: `ant auth login` (or set `ANTHROPIC_API_KEY`). Requests go to `claude-opus-5-5`
with server-side refusal fallbacks. If the API fails, the run continues with the offline writer.

### As a service

```bash
uvicorn unitforge.api:app --port 8000          # or: docker compose up --build  (API + pgvector)
curl -X POST localhost:8000/api/runs -H 'content-type: application/json' \
     -d '{"pr_url": "https://github.com/o/r/pull/1", "comment": true}'          # 202 + run id
curl localhost:8000/api/runs/<id>              # status, metrics, generated tests;  /runs/<id> = HTML report
```

`POST /webhooks/github` accepts GitHub `pull_request` events (HMAC-verified with `GITHUB_WEBHOOK_SECRET`), runs
UnitForge and comments on the PR. A reusable GitHub Action is in [action.yml](action.yml), with a usage example in
[docs/examples/unitforge-pr.yml](docs/examples/unitforge-pr.yml).

### Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | – | use the Claude writer |
| `UNITFORGE_MODEL` / `UNITFORGE_EFFORT` | `claude-opus-5-5` / `high` | writer model and effort |
| `UNITFORGE_OFFLINE` | `0` | `1` forces the offline writer |
| `UNITFORGE_SANDBOX` | `local` | `docker` runs everything in `unitforge-sandbox` (build `Dockerfile.sandbox`) |
| `UNITFORGE_MAX_ATTEMPTS` | `3` | write / repair rounds |
| `UNITFORGE_MAX_MUTANTS` / `UNITFORGE_WORKERS` | `60` / `min(4, CPUs)` | mutation budget and parallelism |
| `UNITFORGE_TEST_TIMEOUT` / `UNITFORGE_SUITE_TIMEOUT` | `120` / `900` | seconds per probe or mutant / per full test-suite run |
| `UNITFORGE_INSTALL_DEPS` | `1` | install the repo and its declared test dependencies into a per-run virtualenv |
| `DATABASE_URL` | – | Postgres with pgvector, otherwise the in-memory index |
| `GITHUB_TOKEN` / `GITHUB_WEBHOOK_SECRET` | – | PR access and comments / webhook verification |

## Evaluation

| | result |
|---|---|
| Example PR: tests passing, coverage, mutation | 59/59 · 8% → 100% · 0% → 94% |
| Prompt-injection recall, **held-out** split of `deepset/prompt-injections` | 18.3% (0% false positives) |
| Guardrail false positives on 595,309 lines of real library code | 0 |
| UnitForge's own test suite | 45 tests (unit, API, sandbox, mutation, end-to-end) |

Regression gates for these run in CI ([evals/run_evals.py](evals/run_evals.py)). The guardrail numbers are
deliberately unflattering. The original patterns looked perfect on 10 hand-written strings and caught 0% of the
public test split. The [evaluation page](docs/evaluation.md) explains both, and why the guardrail is one layer
among several. A benchmark harness for 33 real merged PRs, selected by fixed rules, is in [benchmarks/](benchmarks).
Its results will be published once it has been run.

## Engineering

- **CI** ([ci.yml](.github/workflows/ci.yml)): ruff + mypy; tests on Python 3.11–3.13 with coverage; evals; the
  Docker sandbox + pgvector path against a real Postgres service; API image build, smoke test and Trivy scan;
  `terraform fmt` + `validate`; CodeQL; Dependabot.
- **CD**: on `main`, GitHub OIDC → AWS (no stored keys) → image to ECR → `terraform apply` (ECS Fargate with
  circuit-breaker rollback, RDS Postgres 16 + pgvector, Secrets Manager). See [docs/deployment.md](docs/deployment.md).
- **Security**: threat model and controls in [SECURITY.md](SECURITY.md).
- **Decisions**: [docs/adr](docs/adr). Contributing: [CONTRIBUTING.md](CONTRIBUTING.md). Changes: [CHANGELOG.md](CHANGELOG.md).

```
unitforge/   graph.py (agents) · chunker.py · store.py (index + retrieval) · generators.py (writers)
             sandbox.py · mutation.py · guardrails.py · github.py · api.py · cli.py · report.py · config.py
tests/       unit, API, sandbox, mutation and end-to-end tests
evals/       pipeline + guardrail evals with regression gates
benchmarks/  real-PR selection and benchmark runner
infra/       Terraform (ECS, ECR, RDS, OIDC)
examples/    example repo + PR diff (Python and Java)
```

## Status and limitations

- **Verified**: the full pipeline on the example PR (numbers above), 45 passing tests, the evals, and
  `terraform validate` (1.17.3).
- **Not yet run**: the Claude writer against the live API (it's unit-tested with a fake client; no API key was
  available), the real-PR benchmark, the Docker sandbox and pgvector paths on this machine (no Docker; CI runs
  them), and `terraform apply` on a real AWS account.
- The offline writer writes characterization tests: they pin current behaviour, bugs included. It supports
  parameters of primitive, string, list and dict types. Units it can't build inputs for get no offline tests.
- Mutation testing doesn't detect equivalent mutants, so 100% isn't always reachable (one of the example's 3
  survivors is equivalent).
- Embeddings are feature-hashed identifiers, not a learned code model.
- On ECS the API task is the isolation boundary. One task per run is the next hardening step.

## License

MIT
