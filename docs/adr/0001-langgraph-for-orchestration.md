# ADR 0001: LangGraph for the agent loop

**Status:** accepted

**Context.** The loop is write → run → repair until the tests pass or the budget runs out, with steps that must
always run (guard, scoring). A free-form tool-calling agent would decide its own control flow. That makes runs
harder to reproduce, budget and test.

**Decision.** A LangGraph `StateGraph` with fixed nodes, one conditional edge (`executor → repairer | scorer`) and
a typed state. The LLM is used inside nodes (write, repair), not to choose the next node.

**Consequences.** Runs are reproducible and every node is unit-testable. The guard can't be skipped. Per-node
timings come for free. We give up open-ended exploration, which this task doesn't need.
