# Kairos Research Results Report

**Date:** 2026-11-14 (re-run with 13 cases W01-W13)
**Owner:** M5 (Pranav `pranav-samal`) — Research Integrity
**Protocol:** `research/protocol/v1.yaml` v1.0-partial, benchmark v0.2-dev
**Runner:** `scripts/run_benchmark_matrix.py`

> **Ground truth:** Semi-automated (`ReferenceInterpreterProvider` — human-derived
> propagation maps). See `docs/RESEARCH_LOG.md` Entry R-01.

> **Honest limitation up front:** The current 13 cases all have PROPAGATED or
> clearly-PROPAGATED ground truth at level 0. The proposed engine and B2 both
> achieve 0 false refutations — they tie. To separate them, we need cases where
> B2 would over-refute (a run with complete negative evidence showing no
> propagation, where B2 guesses REFUTED_FOR_RUN without evidence). Those cases
> are the next priority. Until then, the verdict is **Inconclusive on K1**
> despite the PASS label — both methods are perfect on the current benchmark.

---

## 1. Experiment Setup

| Item | Value |
|---|---|
| Benchmark cases | 13 (W01–W13) |
| NOT_PROPAGATED cases | 3 (W11, W12, W13) |
| Loss mechanisms | 6 (mcar, operator, dataset, branch, complete_run, correlated) |
| Loss levels | 0, 10, 30, 50, 70, 90 % |
| Seeds | 1, 7, 42 |
| Total runs | 108 |
| Methods | proposed (FourStateEngine), B1, B2, B3, B4, B5 |
| Primary metric | `false_refutation` |
| Ground truth | ReferenceInterpreterProvider v1.0 |

---

## 2. K1–K8 Verdicts (MCAR, level=0)

| Criterion | Verdict | Detail | Honest note |
|---|---|---|---|
| K1 | PASS* | proposed=0.0 == B2=0.0 | *Both perfect — no discrimination yet. Needs NOT_PROPAGATED-only cases. |
| K2 | PASS | false_refutation=0.0 <= 0.15 | |
| K3 | PASS | false_observation=0.0 | W11-W13 NOT_PROPAGATED cases exercised |
| K4 | PASS | unknown_rate=0.0 | |
| K5 | PASS | proposed recall=1.0 vs B1=0.0 | B1 (static-only) has 0 recall — no OBSERVED predictions |
| K6 | PASS | 1.0->0.89->0.71->0.50->0.29->0.11 | Monotone erosion confirmed |
| K7 | PASS | false_refutation=0.0 at level 0 | |
| K8 | PASS | committed_accuracy=1.0 >= B3=1.0 | |

**Overall verdict: Inconclusive** — K1 passes but proposed ties with B2 (both 0.0).
The benchmark needs cases that force separation before "Supported" can be claimed.

---

## 3. Proposed Engine vs Baselines (MCAR, level=0)

| Method | false_refutation | false_observation | committed_acc | recall_strict | unknown_rate |
|---|---|---|---|---|---|
| **proposed** | **0.0** | **0.0** | **1.0** | **1.0** | **0.0** |
| B1 (static-only) | 0.0 | 0.0 | N/A | 0.0 | 0.0 |
| B2 (negative assumption) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B3 (naive union) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B4 (three-state ablation) | 0.0 | 0.0 | 1.0 | 1.0 | 0.0 |
| B5 (coverage-gated) | 0.0 | 0.0 | 1.0 | 1.0 | 0.1364 |

**Key observations:**
- B1 recall=0.0 confirms runtime evidence is necessary for committed predictions
- B5 unknown_rate=0.1364 — coverage-gated baseline fails on NOT_PROPAGATED cases
- proposed ties B2/B3/B4 at level=0 — separation requires cases with complete negative evidence

---

## 4. Recall Erosion (MCAR, proposed engine)

| Loss Level | recall_strict | false_refutation | committed_acc |
|---|---|---|---|
| 0% | 1.0000 | 0.0 | 1.0 |
| 10% | 0.8947 | 0.0 | 1.0 |
| 30% | 0.7105 | 0.0 | 1.0 |
| 50% | 0.5000 | 0.0 | 1.0 |
| 70% | 0.2895 | 0.0 | 1.0 |
| 90% | 0.1053 | 0.0 | 1.0 |

false_refutation stays 0.0 at ALL loss levels — engine never falsely refutes.

---

## 5. Research Question Answer

**RQ:** Can coverage-aware reasoning reduce false conclusions vs simpler strategies?

**Current finding:** On 13 cases, the proposed engine achieves zero false
refutations and zero false observations. However, it ties with B2 on all metrics
at level=0 because all current NOT_PROPAGATED cases are still resolved correctly
by B2's simpler logic (the cases don't yet include runs where B2 over-refutes).

**Verdict: Inconclusive** — not because the engine fails, but because the current
benchmark does not stress-test the case where B2 is wrong. That requires cases
with partial coverage / complete negative evaluation / mixed granularity.

---

## 6. Limitations

1. **Semi-automated ground truth.** Human-derived. See RESEARCH_LOG.md R-01.
2. **No discriminating cases yet.** proposed == B2 at level=0. Next: add cases
   where B2 must over-refute (a run where the THEN branch never executes and
   B2 would claim REFUTED_FOR_RUN without complete negative evaluation).
3. **13-case SQL subset.** Window functions, outer joins, CTEs not covered.
4. **Synthetic runtime evidence.** Not from a real OpenLineage producer.
5. **Mixed granularity untested** (AQ-4).
6. **correlated mechanism at 70-90%** produces committed_accuracy=None (all evidence removed).

---

## 7. Next Steps

1. Add W14-W16: cases with explicit complete negative evaluation (B2 must be wrong)
2. Add W17-W18: mixed granularity cases (AQ-4)
3. Re-run matrix — if proposed < B2 on false_refutation, verdict becomes Supported

*Runner: `scripts/run_benchmark_matrix.py` | Protocol: `research/protocol/v1.yaml`*
