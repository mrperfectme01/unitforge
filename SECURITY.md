# Security

UnitForge **executes untrusted code**: the code in the pull request and the tests generated for it.
Treat every run as hostile.

## Threat model and controls

| Threat | Control |
|---|---|
| PR code reads secrets from the environment | `sandbox.env_for` strips every variable whose name contains TOKEN, SECRET, KEY or PASSWORD before running anything |
| PR code reaches the network, the host filesystem or other processes | `UNITFORGE_SANDBOX=docker`: `--network none`, read-only root, `--cap-drop ALL`, `no-new-privileges`, CPU / memory / PID limits, only a throw-away repo copy mounted |
| Dependency installation needs a network, and builds run the project's build backend | it is a separate step: only it gets `--network bridge`, the repo is off `PYTHONPATH`, secrets are stripped; dependencies come from the repo's packaging metadata only. Set `UNITFORGE_INSTALL_DEPS=0` to skip it |
| Runaway code | timeouts on every command (`UNITFORGE_TEST_TIMEOUT`, `UNITFORGE_SUITE_TIMEOUT` for whole suites, 600 s for installs) |
| Malicious XML reports (written inside the sandbox, parsed outside) | parsed with `defusedxml` |
| Prompt injection in the PR, its description or repo code | suspicious lines removed and flagged; all repository text fenced as untrusted data; the model returns schema-constrained JSON |
| Generated tests that act out | output check rejects tests using subprocesses, sockets, `eval`/`exec`, file deletion and similar |
| Forged webhooks | `X-Hub-Signature-256` HMAC verified in constant time; no secret configured → 503 |

**Local mode (`UNITFORGE_SANDBOX=local`, the default) is for code you trust.** On a server that runs PRs from
outside contributors, use the Docker sandbox. On ECS, where Docker-in-Docker is not available, the task itself is
the boundary (non-root, ephemeral, no AWS permissions on the task role). The next step is one ECS task per run.

The prompt-injection detector is a regex layer with measured limits (see `evals/results.json`: about 18% recall on
the held-out split of a public injection dataset, 0 false positives on 595k lines of library code). It is one layer
of defence, not the defence.

## Reporting

Please report vulnerabilities privately through GitHub's *Report a vulnerability* (Security tab), not in public issues.
