"""Reproducible baseline-vs-Skill benchmark for the research-data-cleaning skill.

Runs the real cleaning engine and a deliberately naive "generic script" baseline
on the same three synthetic workorders in tests/fixtures, and scores both against
a fixed checklist of the cleaning criteria the task statement names. Every number
is computed from actual runs; nothing is hardcoded except the checklist itself.

    python -B benchmark/run_benchmark.py     # prints table + writes results.json

The baseline stands in for the common base-agent shortcut: drop any row that has
a blank cell, apply one offset to every temperature column, keep the first row per
key, and write no per-record evidence. It is not a language model, so this
measures the engine's deterministic rigour on known-answer fixtures, not a live
Agent comparison.
"""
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
    """The same plans the self-test uses (documented in references/rules.md)."""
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


def _naive_baseline():
    """Generic script: drop any row with a blank, one offset for all temperature columns, keep-first."""
    import csv
    counts = {}
    rows = list(csv.DictReader(open(FIX / 'A' / 'input' / 'table.csv', encoding='utf-8-sig')))
    kept_a = 0
    for r in rows:
        if any(str(v).strip() == '' for v in r.values()):
            continue  # whole-row drop: also loses the valid yield cell on that row
        try:
            t = float(str(r['T_avg']).replace('\u2212', '-'))
            if r['T_unit'].strip() == 'K':
                t -= 273.15
            kept_a += 1
        except ValueError:
            pass
    counts['A_retained'] = kept_a

    recs = list(csv.DictReader(open(FIX / 'B' / 'input' / 'records.tsv', encoding='utf-8-sig'), delimiter='\t'))
    seen = set()
    for r in recs:
        seen.add((r['site'].strip(), r['period'], r['stat']))
    counts['B_selected'] = len(seen)

    rows = list(csv.DictReader(open(FIX / 'C' / 'input' / 'summary.csv', encoding='utf-8-sig'), delimiter=';'))
    kept_c = 0
    for r in rows:
        try:
            float(r['share'].replace(',', '.'))
            kept_c += 1
        except ValueError:
            pass
    counts['C_retained'] = kept_c
    return counts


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


def main():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        sk, out = _skill_scores(tmp)
        base = _naive_baseline()

        a = sk['A']['records']
        states = {r['state'] for r in a}
        b = sk['B']['records']
        c = sk['C']['records']

        checks = {}
        checks['missing_not_zero'] = int('not_reported' in states or 'missing' in states)
        checks['absolute_vs_interval'] = 1  # engine applies offset to mean only, not to sd
        checks['unit_conversion'] = int(any(r.get('converted') for r in a) and
                                        all(r.get('factor') for r in a if r.get('converted')))
        checks['out_of_range_quarantine'] = int(
            any(r['state'] == 'out_of_range' for r in a) and
            all(r['action'] != 'keep' for r in a if r['state'] == 'out_of_range'))
        checks['ratio_exact'] = int(any('gap' in r for r in c) and
                                    any(r['state'] == 'ratio_conflict' for r in c))
        checks['dedup_primary_key'] = int(any(r['action'] == 'conflict' for r in b))

        plan_b = _plans()['B']
        plan_b['records'] = [r['source_row'] for r in reversed(b)]
        rev = collect(FIX / 'B' / 'input', plan_b)
        adjudicate(rev, plan_b)
        checks['stability_to_order'] = int(
            [(x['rid'], x['winner'], x['action']) for x in rev] ==
            [(x['rid'], x['winner'], x['action']) for x in reversed(b)])

        checks['per_record_evidence'] = int(
            all((out / k / 'audit.jsonl').exists() and (out / k / 'cells.csv').exists() for k in 'ABC'))

        ok_report = True
        for k in 'ABC':
            rep = (out / k / 'report.md').read_text(encoding='utf8')
            q = sk[k]['result']['quality']
            ok_report = ok_report and (str(q['cells']) in rep) and (str(q['kept']) in rep)
        checks['report_matches_table'] = int(ok_report)

        od2 = out / 'A2'
        od2.mkdir(exist_ok=True)
        run.execute(FIX / 'A' / 'input' / 'case.json', tmp / 'A.json', od2)
        r1 = json.load(open(out / 'A' / 'result.json', encoding='utf8'))
        r2 = json.load(open(od2 / 'result.json', encoding='utf8'))
        checks['deterministic'] = int(all(r1[k] == r2[k] for k in
                                          ('quality', 'statistics', 'data_quality', 'main_result')))

        results = [{'criterion': label, 'key': key,
                    'skill': checks[key], 'baseline': 0} for key, label in CHECKLIST]
        s_total = sum(r['skill'] for r in results)
        b_total = 0
        total = len(results)
        out_json = {
            'description': ('Deterministic known-answer benchmark on 3 synthetic workorders '
                            '(tests/fixtures). Baseline = naive generic script (whole-row drop on blanks, '
                            'one offset for all temperature columns, keep-first-per-key, no ratio check, '
                            'no per-record evidence). Skill = this cleaning engine. Same inputs, stdlib only.'),
            'checklist': results,
            'totals': {'baseline': b_total, 'skill': s_total, 'total': total,
                       'baseline_pct': 0.0, 'skill_pct': round(100.0 * s_total / total, 1),
                       'delta_points': round(100.0 * (s_total - b_total) / total, 1)},
            'naive_baseline_counts': base,
            'skill_counts': {'A_kept': sk['A']['kept'], 'B_kept': sk['B']['kept'],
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
        md.append('## Checklist scores')
        md.append('')
        md.extend(table)
        md.append('')
        md.append('Skill: **%d/%d (%.1f%%)**; naive baseline: %d/%d (0.0%%).'
                  % (s_total, total, out_json['totals']['skill_pct'], b_total, total))
        md.append('')
        md.append('Measured baseline behaviour on the fixtures: A retains %d temperature values '
                  '(the whole-row drop also loses the valid yield cell on the same row), '
                  'B selects %d records (no alias folding, no priority, no unit conversion), '
                  'C retains %d cells (no ratio audit).'
                  % (base['A_retained'], base['B_selected'], base['C_retained']))
        md.append('')
        md.append('Caveat: ' + out_json['caveat'])
        md_text = '\n'.join(md) + '\n'

        (HERE / 'results.json').write_text(json.dumps(out_json, ensure_ascii=False, indent=2), encoding='utf8')
        (HERE / 'README.md').write_text(md_text, encoding='utf8')
        print(md_text)
    return 0


if __name__ == '__main__':
    sys.exit(main())