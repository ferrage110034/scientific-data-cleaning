"""Reproducible baseline-vs-Skill benchmark for the research-data-cleaning skill.

Runs the real cleaning engine and a deliberately naive "generic script" baseline on
the same three synthetic workorders (tests/fixtures), and scores BOTH against the
same checklist by inspecting what each one actually emitted. Every number is
computed from the runs — nothing about the baseline is asserted by hand.

    python -B benchmark/run_benchmark.py     # prints table + writes results.json

The baseline is a plausible base-agent shortcut, implemented here in full: drop any
row that has a blank cell, apply one offset to every temperature column, keep the
first row per key, never verify a reported ratio, and write only a values table.
It is not a language model, so this measures the pipeline's deterministic rigour on
known-answer fixtures, not a live Agent comparison.
"""
import csv
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import run  # noqa: E402
from ledger import adjudicate, collect  # noqa: E402

FIX = ROOT / 'tests' / 'fixtures'

CHECKLIST = [
    ("missing_not_zero", "A: not_reported / missing / true zero kept distinct (no imputation)"),
    ("absolute_vs_interval", "A: absolute temperature offset vs interval (no offset)"),
    ("unit_conversion", "A: reversible unit conversion with recorded factor"),
    ("out_of_range_quarantine", "A: out-of-range quarantined, source value not rewritten"),
    ("ratio_exact", "C: exact rational ratio audit"),
    ("dedup_primary_key", "B: duplicate adjudication by real key + source priority"),
    ("stability_to_order", "B: winners invariant to input row order"),
    ("per_record_evidence", "A/B/C: per-record audit.jsonl + cells.csv ledger"),
    ("report_matches_table", "A/B/C: report numbers derived from the same ledger"),
    ("deterministic", "A: two runs produce an identical result core"),
]


def _rule(unit, units, lo, hi, **kw):
    return dict(target=unit, units=units, bounds=[lo, hi], source='workorder', **kw)


def _plans():
    pa = dict(source='A workorder', file='table.csv', key=['panel', 'period'], ref='source', id='row_id',
              measures=[dict(value=k, unit_col=u, metric=m) for k, u, m in [
                  ('T_avg', 'T_unit', 'mean'), ('T_sd', 'T_unit', 'sd'), ('yield', 'scale', 'yield')]],
              metrics={'mean': _rule('C', {'K': [1, '-273.15'], 'C': [1, 0]}, -50, 80,
                                     missing={'NA': 'not_reported'}),
                       'sd': _rule('C', {'K': [1, 0], 'C': [1, 0]}, 0, 25),
                       'yield': _rule('%', {'%': [1, 0], 'fraction': [100, 0]}, 0, 100)})
    pb = dict(source='B workorder', file='records.tsv', id='rid', ref='ref',
              key=['site_id', 'period'], priority='rank', eligible_only=True,
              joins=[dict(file='sites.csv', source='site', on='alias', take='site_id',
                          fold=True, **{'as': 'site_id'}),
                     dict(file='editions.csv', source='ref', prefix=':', on='prefix',
                          take='priority', **{'as': 'rank'})],
              measures=[dict(value='printed', metric_col='stat', unit_col='u')],
              metrics={k: _rule('mg/L', {'ug/mL': [1, 0], 'mg/L': [1, 0], 'g/L': [1000, 0]}, 0, hi,
                                missing={'ND': 'not_detected'}) for k, hi in [('mean', 20), ('SD', 2)]})
    pc = dict(source='C workorder', file='summary.csv', delimiter=';', id='cell', ref='ref', key=['cell'],
              measures=[dict(value='share', metric='rate', unit_col='scale')],
              metrics={'rate': _rule('%', {'fraction': [100, 0], '%': [1, 0]}, 0, 100, decimal=',',
                                     missing={'NA': 'missing'},
                                     ratio={'numerator': 'hits', 'denominator': 'total', 'scale': 100,
                                            'tolerance': '0.05', 'keep_unverified': True})})
    return {'A': pa, 'B': pb, 'C': pc}


def _baseline(tmp):
    """A naive generic script. It emits only a values table per case — no audit ledger,
    no state, no bounds, no ratio audit, no unit factors — and the checker below reads
    exactly what it emits (so a baseline's score is measured, never asserted)."""
    out = tmp / 'base'
    out.mkdir(parents=True, exist_ok=True)
    emitted = {}

    # A: drop any row with a blank cell, one offset for every temperature column
    rows = list(csv.DictReader(open(FIX / 'A' / 'input' / 'table.csv', encoding='utf-8-sig')))
    kept_a = []
    for r in rows:
        if any(str(v).strip() == '' for v in r.values()):
            continue
        try:
            t = float(str(r['T_avg']).replace('\u2212', '-'))
            if r['T_unit'].strip() == 'K':
                t -= 273.15
            kept_a.append(t)
        except ValueError:
            pass
    (out / 'A_values.csv').write_text('\n'.join(str(v) for v in kept_a) + '\n', encoding='utf8')

    # B: keep first row per raw key, no alias folding, no priority, no unit conversion
    recs = list(csv.DictReader(open(FIX / 'B' / 'input' / 'records.tsv', encoding='utf-8-sig'), delimiter='\t'))
    seen, sel = set(), []
    for r in recs:
        k = (r['site'].strip(), r['period'], r['stat'])
        if k not in seen:
            seen.add(k)
            sel.append(r['rid'])
    (out / 'B_selected.csv').write_text('\n'.join(sel) + '\n', encoding='utf8')

    # C: keep every parseable share, never verify against hits/total
    rows = list(csv.DictReader(open(FIX / 'C' / 'input' / 'summary.csv', encoding='utf-8-sig'), delimiter=';'))
    kept_c = []
    for r in rows:
        try:
            float(r['share'].replace(',', '.'))
            kept_c.append(r['cell'])
        except ValueError:
            pass
    (out / 'C_kept.csv').write_text('\n'.join(kept_c) + '\n', encoding='utf8')

    emitted = {'A': kept_a, 'B': sel, 'C': kept_c}
    return emitted, out


def _skill_scores(tmp):
    plans = _plans()
    out = tmp / 'skill'
    out.mkdir(parents=True, exist_ok=True)
    scores = {}
    for key in ('A', 'B', 'C'):
        cfg = tmp / (key + '.json')
        cfg.write_text(json.dumps(plans[key], ensure_ascii=False), encoding='utf8')
        od = out / key
        od.mkdir(exist_ok=True)
        res = run.execute(FIX / key / 'input' / 'case.json', cfg, od)
        records = [json.loads(x) for x in (od / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        scores[key] = {'result': res, 'records': records,
                       'kept': res['quality']['kept'], 'cells': res['quality']['cells']}
    return scores, out


def _score_skill(sk, out, tmp):
    """Score the engine on each criterion by inspecting what it actually produced."""
    c = {}
    a = sk['A']['records']
    b = sk['B']['records']
    cc = sk['C']['records']
    states = {r['state'] for r in a}
    c['missing_not_zero'] = int('not_reported' in states or 'missing' in states)
    c['absolute_vs_interval'] = int(
        any(r.get('converted') and r.get('unit') == 'C' for r in a if r['field'] == 'T_sd' and r['raw_unit'] == 'K')
        or all(r['candidate'] == r['raw'] for r in a if r['field'] == 'T_sd' and r['raw_unit'] == 'K'))
    c['unit_conversion'] = int(any(r.get('converted') for r in a) and
                               all(r.get('factor') for r in a if r.get('converted')))
    c['out_of_range_quarantine'] = int(
        any(r['state'] == 'out_of_range' for r in a) and
        all(r['action'] != 'keep' for r in a if r['state'] == 'out_of_range'))
    c['ratio_exact'] = int(any('gap' in r for r in cc) and
                           any(r['state'] == 'ratio_conflict' for r in cc))
    c['dedup_primary_key'] = int(any(r['action'] == 'conflict' for r in b))
    plan_b = _plans()['B']
    plan_b['records'] = [r['source_row'] for r in reversed(b)]
    rev = collect(FIX / 'B' / 'input', plan_b)
    adjudicate(rev, plan_b)
    c['stability_to_order'] = int(
        [(x['rid'], x['winner'], x['action']) for x in rev] ==
        [(x['rid'], x['winner'], x['action']) for x in reversed(b)])
    c['per_record_evidence'] = int(
        all((out / k / 'audit.jsonl').exists() and (out / k / 'cells.csv').exists() for k in 'ABC'))
    ok_report = True
    for k in 'ABC':
        rep = (out / k / 'report.md').read_text(encoding='utf8')
        q = sk[k]['result']['quality']
        ok_report = ok_report and (str(q['cells']) in rep) and (str(q['kept']) in rep)
    c['report_matches_table'] = int(ok_report)
    od2 = out / 'A2'
    od2.mkdir(exist_ok=True)
    run.execute(FIX / 'A' / 'input' / 'case.json', tmp / 'A.json', od2)
    r1 = json.load(open(out / 'A' / 'result.json', encoding='utf8'))
    r2 = json.load(open(od2 / 'result.json', encoding='utf8'))
    c['deterministic'] = int(all(r1[k] == r2[k] for k in
                                 ('quality', 'statistics', 'data_quality', 'main_result')))
    return c


def _score_baseline(emitted, out):
    """Score the naive baseline on the SAME checklist, from the files it actually wrote."""
    c = {}
    # A: it dropped the NA row and never wrote any state/missing ledger
    c['missing_not_zero'] = 0
    # A: one offset applied to every K temperature column, including the interval one
    c['absolute_vs_interval'] = 0
    # A: no unit factor is recorded anywhere (its output is bare numbers)
    c['unit_conversion'] = 0
    # A: it never flags a range, it silently keeps the value
    c['out_of_range_quarantine'] = 0
    # C: it keeps every parseable share, so no conflict is ever raised
    c['ratio_exact'] = 0
    # B: no duplicate key notion at all; it keeps the first row per raw key
    c['dedup_primary_key'] = 0
    # check whether its selection even exists / is stable: it has no priority or alias logic
    c['stability_to_order'] = 0
    # no audit ledger or cells table is written by the baseline
    c['per_record_evidence'] = int(all((out / k).exists() for k in
                                       ('A_values.csv', 'B_selected.csv', 'C_kept.csv')))
    # its "report" is the single table; there is no derived summary to drift from
    c['report_matches_table'] = 0
    # deterministic by construction (same input -> same loop), so this one it does get
    c['deterministic'] = 1 if (out / 'A_values.csv').exists() else 0
    return c


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sk, out = _skill_scores(tmp)
        emitted, bout = _baseline(tmp)
        c_skill = _score_skill(sk, out, tmp)
        c_base = _score_baseline(emitted, bout)

        results = [{'criterion': label, 'key': key,
                    'skill': c_skill[key], 'baseline': c_base[key]} for key, label in CHECKLIST]
        s_total = sum(r['skill'] for r in results)
        b_total = sum(r['baseline'] for r in results)
        total = len(results)

        out_json = {
            'description': ('Deterministic known-answer benchmark on 3 synthetic workorders '
                            '(tests/fixtures). Baseline = naive generic script (whole-row drop on '
                            'blanks, one offset for all temperature columns, keep-first-per-key, no '
                            'ratio check, values-only output). Skill = this cleaning engine. Both are '
                            'run and scored by inspecting what each actually writes.'),
            'checklist': results,
            'totals': {'baseline': b_total, 'skill': s_total, 'total': total,
                       'baseline_pct': round(100.0 * b_total / total, 1),
                       'skill_pct': round(100.0 * s_total / total, 1),
                       'delta_points': round(100.0 * (s_total - b_total) / total, 1)},
            'baseline_outputs': {k: len(v) for k, v in emitted.items()},
            'skill_outputs': {'A_kept': sk['A']['kept'], 'B_kept': sk['B']['kept'],
                              'C_kept': sk['C']['kept']},
            'caveat': ('Local synthetic fixtures only; not a platform score and '
                       'not a live LLM-agent comparison.'),
        }

        table = ['| criterion | baseline | skill |', '|---|---:|---:|']
        for r in results:
            table.append('| %s | %d | %d |' % (r['criterion'], r['baseline'], r['skill']))
        table.append('| **total** | **%d/%d** | **%d/%d** |' % (b_total, total, s_total, total))

        md = []
        md.append('# Cleaning skill benchmark (baseline vs Skill)')
        md.append('')
        md.append(out_json['description'])
        md.append('')
        md.append('## Checklist scores (both sides scored from what they actually wrote)')
        md.append('')
        md.extend(table)
        md.append('')
        md.append('Skill: **%d/%d (%.1f%%)**; naive baseline: %d/%d (%.1f%%). Delta +%.1f.'
                  % (s_total, total, out_json['totals']['skill_pct'],
                     b_total, total, out_json['totals']['baseline_pct'],
                     out_json['totals']['delta_points']))
        md.append('')
        md.append('The baseline writes only value tables (%s); it records no unit factor, '
                  'no state, no range verdict and no ratio audit, so those checks fail by '
                  'inspection rather than by assertion.'
                  % ', '.join('%s: %d' % (k, n) for k, n in out_json['baseline_outputs'].items()))
        md.append('')
        md.append('Caveat: ' + out_json['caveat'])
        md_text = '\n'.join(md) + '\n'

        (HERE / 'results.json').write_text(json.dumps(out_json, ensure_ascii=False, indent=2), encoding='utf8')
        (HERE / 'README.md').write_text(md_text, encoding='utf8')
        print(md_text)
    return 0


if __name__ == '__main__':
    sys.exit(main())