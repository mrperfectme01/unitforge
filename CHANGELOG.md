# Changelog

All notable changes. Format: [Keep a Changelog](https://keepachangelog.com/), versions: [SemVer](https://semver.org/).

## [0.2.0] - 2026-12-18

### Added
- Java parsed with tree-sitter (packages, nested classes, constructors, return types); call graph for both languages.
- Hybrid retrieval: constructor, callees and callers from the call graph, then vector similarity.
- Offline writer: per-parameter boundary values taken from comparisons, calls with defaults, setup sequences for
  stateful objects, constructor arguments, double-run flakiness filter, outcome-diverse test selection.
- Java changed-line coverage (JaCoCo) and Java mutation testing (tree-sitter operator / literal mutants).
- Per-run virtualenv: the repo is installed with its declared test extras, PEP 735 test group and test
  requirements files, so its own suite runs as in its CI (ADR 0005).
- Mutants run against the existing tests that executed their line (coverage.py per-test contexts).
- Mutation scoring before / after (existing tests vs existing + generated), parallel workers, no-coverage, stillborn
  and timed-out mutants (timeouts count as killed, as in PIT).
- Async API jobs, HMAC-verified GitHub webhook, idempotent PR summary comment, reusable GitHub Action.
- CLI: `--pr`, `--base`, `--comment`, `--json`, `--min-mutation-score`.
- Evals: guardrail on the held-out split of `deepset/prompt-injections` and a false-positive check on real
  library code. Benchmark harness for real merged PRs, with fixed selection rules.
- CI: lint + types, Python 3.11-3.13 matrix with coverage, evals, Docker sandbox + pgvector job, image build,
  smoke test and Trivy scan, Terraform fmt/validate, OIDC deploy. Terraform: S3 state, OIDC deploy role,
  encrypted RDS with backups, ECR lifecycle, circuit-breaker rollbacks.

### Changed
- Every command, including the writer's probes, now runs through the sandbox wrapper. Before, probes ran on the host
  even in Docker mode.
- Secrets are stripped from the environment of sandboxed commands.
- Exact hunk-length diff parsing.

### Security
- `defusedxml` for reports produced inside the sandbox.

## [0.1.0] - 2026-12-18
- First working version: LangGraph pipeline, offline writer, pytest + coverage, JUnit, Python mutation testing,
  FastAPI report page, Terraform and CI skeleton.
