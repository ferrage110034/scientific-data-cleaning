# LedgerLab benchmark (baseline vs Skill)

Deterministic known-answer benchmark on 3 synthetic workorders (tests/fixtures). Baseline = naive generic script (generic offset to all temperature columns, mean-impute, keep-first-per-key, no exact-ratio check). Skill = LedgerLab engine. Same inputs, standard library only.

## Correct outcomes

| case | metric | baseline | skill | total |
|---|---|---:|---:|---:|
| A | correct retained values (of 14) | 12 | 14 | 14 |
| B | correct selected records (of 7) | 5 | 7 | 7 |
| C | correct retained cells (of 5) | 5 | 5 | 5 |
| C | ratio conflicts detected (of 2) | 0 | 2 | 2 |
| **all** | **points** | **22** | **28** | **28** |

Skill: 28/28 (100.0%). Baseline: 22/28 (78.6%). Delta: +21.4 points.

## Over-retention (errors of commission)

| case | metric | baseline | skill |
|---|---|---:|---:|
| A | wrong values retained (lower is better) | 9 | 0 |
| B | wrong records selected (lower is better) | 6 | 0 |
| C | wrong cells retained (lower is better) | 6 | 0 |
| **all** | **wrong items kept** | **21** | **0** |

The naive baseline also keeps 21 wrong items the Skill correctly excludes (0).

Caveat: Local synthetic fixtures only; not a platform score and not a live LLM-agent comparison.
