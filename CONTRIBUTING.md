# Contributing

## Setup

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
make install          # dev dependencies + pre-commit hooks
```

You need a JDK (17+) on `PATH` for the Java paths. Docker is only needed for `UNITFORGE_SANDBOX=docker`.

## Before you open a PR

```bash
make lint             # ruff, ruff format, mypy
make test             # fast tests
make test-all         # + the end-to-end run on examples/
make evals            # pipeline + guardrail regression gates
```

CI runs the same steps, plus the Docker sandbox with pgvector, the image build and scan, and `terraform validate`.

## Conventions

- Commits follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `test:`, `ci:`).
- New behaviour comes with a test. A change to a metric needs an eval or a benchmark note.
- Any number in the docs has to come from a recorded run (`evals/results.json`, `benchmarks/results/`).
- Design changes get a short ADR in `docs/adr/`.
