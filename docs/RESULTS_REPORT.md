# Kairos — Results Report (real benchmark matrix)

**Run date:** 2026-11-28 · **Runner:** `scripts/run_benchmark_matrix.py` · **Protocol:** `research/protocol/v1.yaml` (`1.0-partial`) · **Benchmark version:** `v0.2-dev`
**Scope:** 13 committed cases (`research/benchmarks/W01–W13`) × 6 loss mechanisms × 6 loss levels {0, 10, 30, 50, 70, 90} × 3 seeds {1, 7, 42} = **108 real runs**. Plumbing-only artifacts are excluded.

Reproduce:

```bash
python scripts/run_benchmark_matrix.py
# writes the tracked research/results/summary.json and summary.md;
# per-cell artifacts stay ignored
```

> **Headline: Inconclusive.** At 0 % loss the proposed engine scores `committed_accuracy = 1.0` and so do B2, B3, B4 and B5. The engine does **not** separate from trivial baselines on this benchmark, so nothing here supports a claim that the four-state engine is better. What the run does establish is that the pipeline executes deterministically on committed cases, records its hashes, and shows the expected recall erosion under loss.

---

## 1. Kill criteria (MCAR, level = 0)

| Criterion | Verdict | Detail |
| --- | --- | --- |
| K1 | PASS | proposed false_refutation = 0.0 = B2 |
| K2 | PASS | false_refutation 0.0 ≤ 0.15 |
| K3 | PASS | false_observation 0.0 |
| K4 | PASS | unknown_rate 0.0 |
| K5 | PASS | proposed recall 1.0 vs B1 0.0 |
| K6 | PASS | recall is monotone non-increasing across loss levels |
| K7 | PASS | false_refutation 0.0 at level 0 |
| K8 | **INCONCLUSIVE** | committed_acc 1.0 == B3 1.0 |
| Baseline separation | **INCONCLUSIVE** | best baseline B2 also 1.0 |

**Overall: Inconclusive — no baseline separation.**

## 2. Proposed engine vs baselines (level 0, macro-averaged over 3 seeds)

| Method | false_refutation | false_observation | committed_acc | recall_strict | unknown_rate |
| --- | --- | --- | --- | --- | --- |
| proposed | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B1 (static only) | 0.0 | 0.0 | — | 0.0 | 0.0 |
| B2 (absence = negative) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B3 (union) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B4 (three-state) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B5 (coverage-gated) | 0.0 | 0.0 | 1.0 | 1.0 | 0.1364 |

The same pattern holds for the operator, dataset, branch, complete-run and correlated mechanisms.

## 3. Recall erosion under MCAR loss (proposed engine)

| Loss level | recall_strict | false_refutation | committed_acc |
| --- | --- | --- | --- |
| 0 % | 1.0000 | 0.0 | 1.0 |
| 10 % | 0.8947 | 0.0 | 1.0 |
| 30 % | 0.7105 | 0.0 | 1.0 |
| 50 % | 0.5000 | 0.0 | 1.0 |
| 70 % | 0.2895 | 0.0 | 1.0 |
| 90 % | 0.1053 | 0.0 | 1.0 |

Recall falls as evidence is removed while `committed_accuracy` stays 1.0, because the engine withholds commitment (`POSSIBLE`/`UNKNOWN`) instead of guessing. That is the intended safety behaviour, but it is **not** evidence of superiority: B2–B5 show the same level-0 numbers.

## 4. Why the benchmark cannot separate the methods

1. **Ground truth is human-derived.** `ReferenceInterpreterProvider` maps are written by hand; `GroundTruthProvider.determine` still raises `NotImplementedError`. Semi-automated truth can share assumptions with the static candidates it is meant to test.
2. **Runtime evidence is constructed from ground-truth labels** in the current pipeline (see the generated limitations). At 0 % loss this makes the task close to tautological for every method that consumes that evidence.
3. **The case set is small and homogeneous.** 13 cases over nine SQL constructs, no mixed granularity, no ambiguous/partial-coverage case that forces a method to differ.
4. **K8 and K1 are stated as pass/tie.** Equality with a baseline is not a win; the generator now marks it `INCONCLUSIVE` and reports baseline separation explicitly.

## 5. What must change before any positive claim

1. **Break the circularity:** derive runtime evidence from an independent capture path (or state that no column-level runtime claim is possible and score only the static/time dimension).
2. **Add discriminating cases:** complete negative evidence, partial coverage, ambiguous branches, mixed granularity, and cases where B2's "absence = not propagated" is necessarily wrong.
3. **Machine-verified truth or an explicit downgrade:** close the ProvSQL spike or keep the reference-interpreter limitation prominent in every table.
4. **Report separation, not accuracy:** the primary number should be the gap between the engine and the best baseline, with confidence intervals across seeds.
5. Only then may `docs/BENCHMARK_RESULTS.md` and any demo slide quote a verdict.

## 6. Limitations (verbatim from the run artifact)

- Semi-automated ground truth (`ReferenceInterpreterProvider`), not machine-verified ProvSQL traces (RESEARCH_LOG R-01).
- 13-case SQL subset; no cross-granularity cases.
- Runtime evidence is dataset-level and synthetic.
- Plumbing-mode numbers excluded from this report.

## 7. Status of the claim

| Claim | Status |
| --- | --- |
| The matrix runs deterministically and records protocol/GT/prediction hashes + git SHA | **Verified** |
| Recall erodes monotonically as evidence is lost | **Verified** |
| The four-state engine avoids false refutation at level 0 | **Verified on this benchmark** |
| The engine outperforms B2–B5 | **Not demonstrated** |
| The result generalises beyond these 13 cases | **Not demonstrated** |

`docs/BENCHMARK_RESULTS.md` remains the plumbing-mode record. This report supersedes its "Supported" framing for the real run and must be cited instead.
