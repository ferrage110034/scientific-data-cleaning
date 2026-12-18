# Cleaning skill benchmark (baseline vs Skill)

Deterministic known-answer benchmark on 3 synthetic workorders (tests/fixtures). Baseline = naive generic script (whole-row drop on blanks, one offset for all temperature columns, keep-first-per-key, no ratio check, values-only output). Skill = this cleaning engine. Both are run and scored by inspecting what each actually writes.

## Checklist scores (both sides scored from what they actually wrote)

| criterion | baseline | skill |
|---|---:|---:|
| A: not_reported / missing / true zero kept distinct (no imputation) | 0 | 1 |
| A: absolute temperature offset vs interval (no offset) | 0 | 1 |
| A: reversible unit conversion with recorded factor | 0 | 1 |
| A: out-of-range quarantined, source value not rewritten | 0 | 1 |
| C: exact rational ratio audit | 0 | 1 |
| B: duplicate adjudication by real key + source priority | 0 | 1 |
| B: winners invariant to input row order | 0 | 1 |
| A/B/C: per-record audit.jsonl + cells.csv ledger | 1 | 1 |
| A/B/C: report numbers derived from the same ledger | 0 | 1 |
| A: two runs produce an identical result core | 1 | 1 |
| **total** | **2/10** | **10/10** |

Skill: **10/10 (100.0%)**; naive baseline: 2/10 (20.0%). Delta +80.0.

The baseline writes only value tables (A: 5, B: 11, C: 11); it records no unit factor, no state, no range verdict and no ratio audit, so those checks fail by inspection rather than by assertion.

Caveat: Local synthetic fixtures only; not a platform score and not a live LLM-agent comparison.
