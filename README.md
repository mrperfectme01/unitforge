# UnitForge: agentic test generation for pull requests

UnitForge reads a GitHub pull request and finds the Python and Java functions the PR changed. It pulls in related code through RAG over an AST-chunked vector index and writes **pytest** and **JUnit 5** tests for those functions. It runs the tests in a sandbox and feeds failures back to the writer agent. It scores the result by **changed-line coverage gain** and **mutation score**.

![UnitForge run report](docs/screenshot.png)

*The screenshot is a real run on the example PR in `examples/` (offline writer, no LLM). Results: 29/29 generated tests pass, changed-line coverage went from 10% to 70%, and the mutation score is 57% (17 of 30 mutants killed). The guardrail flagged the injection comment planted in the PR.*

## Architecture

```
GitHub PR ──► planner ──► retriever ──► writer ──► guard ──► executor ──► scorer ──► report / API
  (diff)     parse diff,   AST chunks →   Claude or   output    sandboxed    coverage gain,
             pick changed  vector index   offline     safety    pytest /     mutation score
             units, scan   (pgvector or   writer      checks    JUnit run
             for prompt    in-memory)                              │
             injection                     ▲                       │ failures & attempts left
                                           └──── repairer ◄────────┘
```

The graph is a LangGraph `StateGraph` ([unitforge/graph.py](unitforge/graph.py)). Each node is one agent role.

| Component | File | What it does |
|---|---|---|
| Diff / PR intake | [diff.py](unitforge/diff.py) | Parses unified diffs into the new-side line numbers each file adds. Fetches PR diffs from the GitHub API. |
| AST chunker | [chunker.py](unitforge/chunker.py) | Python via `ast` (functions, classes, methods with params and types). Java via brace-matched method declarations. |
| Vector index | [store.py](unitforge/store.py) | Feature-hashed identifier embeddings. Uses **pgvector** (`<=>` cosine) when `DATABASE_URL` is set and an in-memory numpy index otherwise. |
| Writers | [generators.py](unitforge/generators.py) | `ClaudeWriter` (Claude Opus 5.5, used when Anthropic credentials exist) and `OfflineWriter` (characterization tests: it probes the changed code with typed sample inputs in a subprocess and pins the behaviour it observes). |
| Guardrails | [guardrails.py](unitforge/guardrails.py) | Flags and strips injection-like lines from the PR and retrieved code, and fences code as untrusted data in prompts. Rejects generated tests that use the shell, network or filesystem. |
| Sandbox | [sandbox.py](unitforge/sandbox.py) | Copies the repo to a temp dir and runs pytest under `coverage` and JUnit via the console launcher. Set `UNITFORGE_SANDBOX=docker` to run inside the `--network none` sandbox image instead. |
| Mutation testing | [mutation.py](unitforge/mutation.py) | AST mutants (operator, comparison, boolean and constant flips) on the changed Python lines. |
| API | [api.py](unitforge/api.py) | FastAPI: `POST /api/runs`, `GET /api/runs/{id}`, an HTML report at `/runs/{id}`, and `/healthz`. |
| Evals | [evals/run_evals.py](evals/run_evals.py) | Pipeline thresholds (pass rate, coverage gain, mutation score) and guardrail recall / false-positive rate. CI fails when a threshold is missed. |
| Infra | [infra/terraform](infra/terraform) | ECR, an ECS Fargate service, RDS Postgres 16 (pgvector), Secrets Manager wiring and CloudWatch logs. |
| CI/CD | [.github/workflows/ci.yml](.github/workflows/ci.yml) | Tests, evals and `terraform validate`. On `main`, builds the image, pushes it to ECR and runs `terraform apply` (needs AWS OIDC role variables). |

## Run it

```bash
python -m venv .venv && .venv/Scripts/activate      # or source .venv/bin/activate
pip install -r requirements.txt

# example PR shipped in examples/ (Python + Java)
python -m unitforge run --repo examples/shop --diff examples/shop.diff

# any public GitHub PR
python -m unitforge run --pr https://github.com/<owner>/<repo>/pull/<n>

# API + report page
uvicorn unitforge.api:app --port 8000

# tests and evals
pytest tests -q
python evals/run_evals.py
```

To use Claude as the writer, set `ANTHROPIC_API_KEY` (or run `ant auth login`). Requests go to `claude-opus-5-5` with server-side refusal fallbacks enabled. `UNITFORGE_OFFLINE=1` forces the offline writer. Java execution needs a JDK; the JUnit console jar downloads on first use to `~/.unitforge/`.

## Status and limitations

This is an early working version. It is honest about what it does and doesn't do:

- **Verified locally:** the full graph on the example PR (results above), 6 unit/e2e tests and the eval script. All runs so far used the **offline writer**. No Claude-generated tests have been run yet, because no API key was available.
- **Not yet done:** Terraform was not applied to AWS and the deploy job has not run. The Docker sandbox path is written but was not run (no Docker on the dev machine). The Terraform has no remote state backend yet.
- The embeddings are feature-hashed identifiers, not a learned embedding model.
- Java gets tests and pass/fail results, but no coverage or mutation score yet (JaCoCo/PIT are the natural next step).
- The offline writer tests public methods on a default-constructed object, so methods that need prior state (e.g. `Cart.remove`) get weak tests. The surviving mutants in the report show this.
- The guardrail eval set is small and hand-written. Its 100% recall / 0% false-positive result is a smoke test, not a benchmark.
