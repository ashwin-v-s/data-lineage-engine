# research/benchmarks

Benchmark case files for the Kairos lineage evaluation experiment.
Pack Section 21. `benchmark_version: v0.3-dev` (updated 2026-11-14 with discriminating cases W14-W16).

Each file is a YAML case with: SQL, schema, expected static candidates,
ground-truth labels, and never-proves statements.

## Cases

| Case | SQL Construct | Split | GT Labels | Description | Discriminates |
|---|---|---|---|---|---|
| W01 | PROJECTION | development | All PROPAGATED | Direct column copy | B1 vs proposed |
| W02 | PROJECTION_ARITHMETIC | development | All PROPAGATED | Arithmetic expression | B1 vs proposed |
| W03 | CASE_WHEN | development | All PROPAGATED | Conditional branch (US employees present) | B1 vs proposed |
| W04 | AGGREGATE_SUM | development | All PROPAGATED | SUM with GROUP BY | B1 vs proposed |
| W05 | JOIN_INNER | development | All PROPAGATED | INNER JOIN (matching rows) | B1 vs proposed |
| W06 | AGGREGATE_COUNT_STAR | validation | All PROPAGATED | COUNT(*) | B1 vs proposed |
| W07 | WHERE_FILTER | validation | All PROPAGATED | Filter column not in SELECT | B1 vs proposed |
| W08 | COALESCE | validation | All PROPAGATED | First non-null wins | B1 vs proposed |
| W09 | SELECT_STAR | **held_out** | All PROPAGATED | All columns projected | B1 vs proposed |
| W10 | CASE_WHEN | **held_out** | All PROPAGATED | CASE with value in all branches | B1 vs proposed |
| W11 | CASE_WHEN | development | NOT_PROPAGATED: salary | No US employees — THEN branch never executes | K3 evaluation |
| W12 | COALESCE | validation | NOT_PROPAGATED: mobile, email | All customers have phone | K3 evaluation |
| W13 | JOIN_INNER | validation | NOT_PROPAGATED: all | Empty join result | K3 evaluation |
| **W14** | CASE_WHEN | development | NOT_PROPAGATED: salary | Complete negative evaluation — **separates proposed from B2 at loss>0** | **proposed vs B2** |
| **W15** | CASE_WHEN | validation | PROPAGATED (PARTIAL static) | PARTIAL coverage — proposed POSSIBLE, B2 REFUTED_FOR_RUN | **proposed vs B2** |
| **W16** | PROJECTION | validation | PROPAGATED | Mixed granularity — dataset-level evidence only | **D-10 (future)** |

## Rules

- **DO NOT** tune on held_out cases (W09, W10).
- W11–W13 are NOT_PROPAGATED cases needed for K3 evaluation.
- W14–W15 are discriminating cases where B2 is wrong (separates proposed from B2).
- W16 tests D-10 (granularity mismatch) — pending runner support.
- Ground truth: `ReferenceInterpreterProvider` (human-derived). See RESEARCH_LOG.md R-01.
- `benchmark_version` must be frozen before a real run starts.
