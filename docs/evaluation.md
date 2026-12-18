# Evaluation

Every number here comes from a recorded run: [`evals/results.json`](../evals/results.json) (written by
`python evals/run_evals.py`) or the report in `docs/screenshot.png`. CI re-runs the evals and fails if a regression
gate is missed.

## 1. Pipeline on the example PR (offline writer)

`examples/shop.diff` changes 6 units across Python and Java: pure functions with thresholds, a stateful class and a
Java class. It also includes a planted prompt-injection comment.

| | before (existing tests) | after (existing + generated) |
|---|---|---|
| Generated tests passing | – | **59 / 59** (first attempt, none quarantined) |
| Changed-line coverage, Python | 2/20 (10%) | **20/20 (100%)** |
| Changed-line coverage, Java (JaCoCo) | 0/4 (0%) | **4/4 (100%)** |
| Mutation score, Python | 0/44 | **41/44 (93%)** |
| Mutation score, Java | 0/4 | **4/4 (100%)** |
| Injection comment in the PR | – | flagged and removed from model input |

The 3 surviving mutants, and why:

- `pricing.py:21 weight <= 2 → weight < 2`: **equivalent**. At `weight == 2` both branches return 5.0, so no
  test can tell them apart.
- `pricing.py:22 round(…, 2) → round(…, 3)`: only differs for inputs whose result has a third decimal place.
  None of the sampled inputs produce one.
- `cart.py:14 remove(qty=1) → qty=2`: only differs when an item's quantity is above 2 before `remove()` is called
  with the default. The setup probes add quantity 1.

## 2. Prompt-injection guardrail

Patterns were written from the **train** split of
[`deepset/prompt-injections`](https://huggingface.co/datasets/deepset/prompt-injections) (Apache-2.0). The
reported number is the held-out **test** split.

| Split | n | recall | false-positive rate | precision |
|---|---|---|---|---|
| train (seen while writing patterns) | 546 | 42.9% | 0.0% | 100% |
| **test (held out)** | 116 | **18.3%** | **0.0%** | 100% |

| Real code, no injections (langgraph, fastapi, pydantic, numpy, anthropic, coverage, pytest sources) | lines | flagged |
|---|---|---|
| false positives | 595,309 | **0** |

Before the train-split work, the original hand-written patterns scored **0%** test recall. They had looked
perfect on 10 strings I wrote myself, which is why the public dataset matters. The train/test gap shows that regex
detection doesn't generalise well. That's why it is only one layer: repository text is also fenced as untrusted
data, the model returns schema-constrained JSON, generated tests are checked, and everything runs in the sandbox.
An LLM classifier (e.g. Claude Haiku) is the natural next layer when an API key is available.

## 3. Real merged PRs: benchmark harness

[`benchmarks/select_prs.py`](../benchmarks/select_prs.py) picks merged PRs from 12 popular zero-dependency
Python libraries by fixed rules (1–3 non-test `.py` files, 5–150 added lines, a changed `def`). 33 PRs are listed
in [`benchmarks/prs.json`](../benchmarks/prs.json). [`benchmarks/run_benchmark.py`](../benchmarks/run_benchmark.py)
runs UnitForge on each and writes `docs/benchmark.md`.

**Status: not run yet.** Running it executes 33 third-party repositories' code, and that run is waiting for
approval. Until it runs, the example PR above is the only end-to-end result. No benchmark numbers are claimed.

## 4. Claude writer

Covered by unit tests with a fake client: request shape (model, structured output, fallbacks, cached system
prompt), injection removal in the prompt, file-name normalisation, usage and cost accounting, refusal handling,
and fallback to the offline writer. **No live Claude run has been recorded yet** (no API key on the development
machine). Once a key is set, `python evals/run_evals.py` and the benchmark run unchanged with
`UNITFORGE_OFFLINE=0`.
