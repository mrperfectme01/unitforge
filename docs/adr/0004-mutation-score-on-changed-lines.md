# ADR 0004: Score tests by changed-line coverage and mutation score

**Status:** accepted

**Context.** "The generated tests pass" says nothing about whether they would catch a bug. Coverage says what ran,
not what was checked.

**Decision.** Report changed-line coverage and a mutation score restricted to the PR's added lines, each
**before** (existing tests) and **after** (existing + generated), so the generated tests' contribution is visible.
Mutants: operator, comparison-boundary, negation, constant, boolean, `not`-removal and return-value changes (Python
via `ast`, Java via tree-sitter). Uncovered mutants are survivors without running, uncompilable ones are dropped,
and work is parallel across repo copies.

**Consequences.** Equivalent mutants are not detected, so 100% isn't always reachable. Runs cost one test-suite
execution per mutant (capped by `UNITFORGE_MAX_MUTANTS`).
