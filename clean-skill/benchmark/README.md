# Cleaning skill benchmark (baseline vs Skill)

Deterministic known-answer benchmark on 3 synthetic workorders (tests/fixtures). Baseline = naive generic script (whole-row drop on blanks, one offset for all temperature columns, keep-first-per-key, no ratio check, no per-record evidence). Skill = this cleaning engine. Same inputs, stdlib only.

## Checklist scores

| criterion | baseline | skill |
|---|---:|---:|
| A: not_reported / missing / true zero kept distinct (no imputation) | 0 | 1 |
| A: absolute temperature offset vs interval (no offset) | 0 | 1 |
| A: reversible unit conversion with recorded factor | 0 | 1 |
| A: out-of-range quarantined, source value not rewritten | 0 | 1 |
| C: exact rational ratio audit | 0 | 1 |
| B: duplicate adjudication by real key + source priority | 0 | 1 |
| B: winners invariant to input row order | 0 | 1 |
| A/B/C: per-record audit.jsonl + cells.csv ledger | 0 | 1 |
| A/B/C: report numbers derived from the same ledger | 0 | 1 |
| A: two runs produce an identical result core | 0 | 1 |
| **total** | **0/10** | **10/10** |

Skill: **10/10 (100.0%)**; naive baseline: 0/10 (0.0%).

Measured baseline behaviour on the fixtures: A retains 5 temperature values (the whole-row drop also loses the valid yield cell on the same row), B selects 11 records (no alias folding, no priority, no unit conversion), C retains 11 cells (no ratio audit).

Caveat: Local synthetic fixtures only; not a platform score and not a live LLM-agent comparison.
