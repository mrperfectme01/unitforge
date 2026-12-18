# ADR 0002: A deterministic offline writer next to the LLM writer

**Status:** accepted

**Context.** Without an API key, or during an API outage, the pipeline would otherwise produce nothing. CI and the
evals also need a writer that is free and deterministic.

**Decision.** A characterization ("golden master") writer that probes the changed code in the sandbox and pins
observed behaviour. Inputs are boundary-aware, stateful objects get setup calls, flaky outcomes are filtered,
and tests are selected for diverse outcomes. The graph falls back to it on any Claude error.

**Consequences.** The pipeline always produces something measurable. The weakness is documented: it pins current
behaviour, bugs included. It's the floor, not the ceiling.
