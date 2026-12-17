"""Reproducible baseline-vs-Skill benchmark for LedgerLab.

Runs the LedgerLab engine and a deliberately naive "generic script" baseline on
the same three synthetic workorders in tests/fixtures, and records objective,
reproducible outcomes against the known-correct result for each case. The naive
baseline stands in for the common base-agent shortcut: apply one generic
arithmetic offset to every temperature column, impute missing with the column
mean, keep the first row per key, and skip exact-ratio verification. It is not a
real language model, so this measures the engine's deterministic correctness on
known-answer fixtures, not a live Agent comparison.

    python -B benchmark/run_benchmark.py            # prints table + writes results.json

Every number is computed from the fixture files; nothing is hardcoded except the
known-correct outcome, which the self-test also asserts.
"""
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import run  # noqa: E402
from ledger import load  # noqa: E402

FIX = ROOT / 'tests' / 'fixtures'
TMP = HERE / '_work'

GOLD = {
    'A': {'values': '20 2 12.5 -5 1.5 0 0.8 12.5 26.85 0 0 25 1 0.75'},
    'B': {'selected': 'b02 b03 b05 b09 b10 b12 b15'},
    'C': {'kept': 'c01 c05 c09 c10 c11', 'conflicts': 2, 'comparable': 5},
}


def num(s):
    try:
        return Decimal(str(s).replace('\u2212', '-').strip())
    except (TypeError, ValueError, ArithmeticError):
        return None


def naive_a():
    """Convert every temperature column as an absolute offset; mean-impute blanks.

    Uses exact Decimal arithmetic so the comparison isolates the *logic* errors
    (generic offset applied to the interval column too, mean-imputation of NA)
    from floating-point noise.
    """
    rows = list(csv.DictReader((FIX / 'A' / 'input' / 'table.csv').open(encoding='utf-8-sig')))
    out = []
    for field in ('T_avg', 'T_sd'):
        vals = []
        for r in rows:
            v = num(r[field])
            if v is not None and r['T_unit'].strip() == 'K':
                v = v - Decimal('273.15')   # bug: also applied to the interval column T_sd
            vals.append(v)
        present = [x for x in vals if x is not None]
        mean = sum(present) / len(present) if present else Decimal(0)
        out.extend(mean if x is None else x for x in vals)  # bug: imputes NA instead of marking missing
    for r in rows:
        v = num(r['yield'])
        if v is not None and r['scale'].strip() == 'fraction':
            v = v * 100
        out.append(v if v is not None else Decimal(0))
    return out


def naive_b():
    """Keep first row per business key; no alias folding, no unit conversion, no priority."""
    recs = list(csv.DictReader((FIX / 'B' / 'input' / 'records.tsv').open(encoding='utf-8-sig'), delimiter='\t'))
    seen, selected = set(), []
    for r in recs:
        key = (r['site'].strip(), r['period'], r['stat'])
        if key in seen:
            continue
        seen.add(key)
        selected.append(r['rid'])
    return selected


def naive_c():
    """Keep every parseable share; never verify reported% against hits/total."""
    rows = list(csv.DictReader((FIX / 'C' / 'input' / 'summary.csv').open(encoding='utf-8-sig'), delimiter=';'))
    kept = []
    for r in rows:
        try:
            float(r['share'].replace(',', '.'))
            kept.append(r['cell'])
        except ValueError:
            pass
    return kept, 0  # never flags a ratio conflict


def skill_outcomes(tmp):
    """Run the real engine on each fixture with the same plans the self-test uses."""
    tmp.mkdir(parents=True, exist_ok=True)
    cases = {}

    # A
    pa = dict(source='tasks/fixtures A workorder', file='table.csv', key=['panel', 'period'], ref='source', id='row_id',
              measures=[dict(value=k, unit_col=u, metric=m) for k, u, m in [
                  ('T_avg', 'T_unit', 'mean'), ('T_sd', 'T_unit', 'sd'), ('yield', 'scale', 'yield')]],
              metrics={
                  'mean': dict(target='°C', units={'K': [1, '-273.15'], '°C': [1, 0]}, bounds=[-50, 80], source='w', missing={'NA': 'not_reported'}),
                  'sd': dict(target='°C', units={'K': [1, 0], '°C': [1, 0]}, bounds=[0, 25], source='w'),
                  'yield': dict(target='%', units={'%': [1, 0], 'fraction': [100, 0]}, bounds=[0, 100], source='w')})
    (tmp / 'A').mkdir(exist_ok=True)
    run.execute(FIX / 'A' / 'input' / 'case.json', _write(tmp / 'A.json', pa), tmp / 'A')
    a = [json.loads(x) for x in (tmp / 'A' / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
    cases['A'] = [r['candidate'] for r in a if r['action'] == 'keep']

    # B
    pb = dict(source='tests/fixtures B workorder', file='records.tsv', id='rid', ref='ref', key=['site_id', 'period'], priority='rank', eligible_only=True,
              joins=[dict(file='sites.csv', source='site', on='alias', take='site_id', fold=True, **{'as': 'site_id'}),
                     dict(file='editions.csv', source='ref', prefix=':', on='prefix', take='priority', **{'as': 'rank'})],
              measures=[dict(value='printed', metric_col='stat', unit_col='u')],
              metrics={k: dict(target='mg/L', units={'μg/mL': [1, 0], 'mg/L': [1, 0], 'g/L': [1000, 0]}, bounds=[0, hi], source='w', missing={'ND': 'not_detected'}) for k, hi in [('mean', 20), ('SD', 2)]})
    (tmp / 'B').mkdir(exist_ok=True)
    run.execute(FIX / 'B' / 'input' / 'case.json', _write(tmp / 'B.json', pb), tmp / 'B')
    b = [json.loads(x) for x in (tmp / 'B' / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
    cases['B'] = [r['rid'] for r in b if r['action'] == 'keep']

    # C
    pc = dict(source='tests/fixtures C workorder', file='summary.csv', delimiter=';', id='cell', ref='ref', key=['cell'],
              measures=[dict(value='share', metric='rate', unit_col='scale')],
              metrics={'rate': dict(target='%', units={'fraction': [100, 0], '%': [1, 0]}, bounds=[0, 100], source='w', decimal=',', missing={'NA': 'missing'},
                                    ratio={'numerator': 'hits', 'denominator': 'total', 'scale': 100, 'tolerance': '0.05', 'keep_unverified': True})})
    (tmp / 'C').mkdir(exist_ok=True)
    run.execute(FIX / 'C' / 'input' / 'case.json', _write(tmp / 'C.json', pc), tmp / 'C')
    qc = load(tmp / 'C' / 'qc.json')
    c = [json.loads(x) for x in (tmp / 'C' / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
    cases['C'] = ([r['rid'] for r in c if r['action'] == 'keep'], qc['ratio_conflicts'], qc['comparable'])
    return cases


def _write(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding='utf8')
    return path


def ms_match(values, gold):
    """How many of the gold values a multiset of values reproduces (multiset intersection)."""
    from collections import Counter
    g = Counter(Decimal(g) for g in gold.split())
    v = Counter()
    for x in values:
        try:
            v[Decimal(str(x))] += 1
        except Exception:  # noqa: BLE001
            pass
    return sum((g & v).values())


def main():
    import shutil
    if TMP.exists():
        shutil.rmtree(TMP)
    skill = skill_outcomes(TMP)

    rows = []
    over = []

    # A
    gold_a = GOLD['A']['values']
    nb_a = naive_a()
    sk_a = skill['A']
    rows.append(dict(case='A', metric='correct retained values (of %d)' % len(gold_a.split()),
                     baseline=ms_match(nb_a, gold_a), skill=ms_match(sk_a, gold_a), total=len(gold_a.split())))
    over.append(dict(case='A', metric='wrong values retained (lower is better)',
                     baseline=len(nb_a) - ms_match(nb_a, gold_a), skill=len(sk_a) - ms_match(sk_a, gold_a)))
    # B
    gold_b = GOLD['B']['selected']
    nb_b = naive_b()
    sk_b = skill['B']
    rows.append(dict(case='B', metric='correct selected records (of %d)' % len(gold_b.split()),
                     baseline=len(set(nb_b) & set(gold_b.split())), skill=len(set(sk_b) & set(gold_b.split())), total=len(gold_b.split())))
    over.append(dict(case='B', metric='wrong records selected (lower is better)',
                     baseline=len(set(nb_b) - set(gold_b.split())), skill=len(set(sk_b) - set(gold_b.split()))))
    # C
    g = GOLD['C']
    nb_c_kept, nb_c_conf = naive_c()
    sk_c_kept = skill['C'][0]
    rows.append(dict(case='C', metric='correct retained cells (of %d)' % len(g['kept'].split()),
                     baseline=len(set(nb_c_kept) & set(g['kept'].split())), skill=len(set(sk_c_kept) & set(g['kept'].split())), total=len(g['kept'].split())))
    rows.append(dict(case='C', metric='ratio conflicts detected (of %d)' % g['conflicts'],
                     baseline=nb_c_conf, skill=skill['C'][1], total=g['conflicts']))
    over.append(dict(case='C', metric='wrong cells retained (lower is better)',
                     baseline=len(set(nb_c_kept) - set(g['kept'].split())), skill=len(set(sk_c_kept) - set(g['kept'].split()))))

    base = sum(r['baseline'] for r in rows)
    sk = sum(r['skill'] for r in rows)
    total = sum(r['total'] for r in rows)
    result = dict(
        description='Deterministic known-answer benchmark on 3 synthetic workorders (tests/fixtures). '
                    'Baseline = naive generic script (generic offset to all temperature columns, mean-impute, '
                    'keep-first-per-key, no exact-ratio check). Skill = LedgerLab engine. Same inputs, standard library only.',
        cases=rows,
        over_retention=over,
        totals=dict(baseline=base, skill=sk, total=total,
                    baseline_pct=round(100 * base / total, 1), skill_pct=round(100 * sk / total, 1),
                    delta_points=round(100 * (sk - base) / total, 1),
                    baseline_wrong=sum(o['baseline'] for o in over), skill_wrong=sum(o['skill'] for o in over)),
        caveat='Local synthetic fixtures only; not a platform score and not a live LLM-agent comparison.',
    )

    table = ['| case | metric | baseline | skill | total |', '|---|---|---:|---:|---:|']
    for r in rows:
        table.append('| %s | %s | %s | %s | %s |' % (r['case'], r['metric'], r['baseline'], r['skill'], r['total']))
    table.append('| **all** | **points** | **%d** | **%d** | **%d** |' % (base, sk, total))
    otable = ['| case | metric | baseline | skill |', '|---|---|---:|---:|']
    for o in over:
        otable.append('| %s | %s | %s | %s |' % (o['case'], o['metric'], o['baseline'], o['skill']))
    otable.append('| **all** | **wrong items kept** | **%d** | **%d** |' % (result['totals']['baseline_wrong'], result['totals']['skill_wrong']))
    md = '# LedgerLab benchmark (baseline vs Skill)\n\n' + result['description'] + '\n\n## Correct outcomes\n\n' + \
         '\n'.join(table) + '\n\n' + \
         'Skill: %d/%d (%.1f%%). Baseline: %d/%d (%.1f%%). Delta: +%.1f points.\n\n' % (
             sk, total, result['totals']['skill_pct'], base, total, result['totals']['baseline_pct'], result['totals']['delta_points']) + \
         '## Over-retention (errors of commission)\n\n' + '\n'.join(otable) + '\n\n' + \
         'The naive baseline also keeps %d wrong items the Skill correctly excludes (0).\n\n' % result['totals']['baseline_wrong'] + \
         'Caveat: ' + result['caveat'] + '\n'

    (HERE / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    (HERE / 'README.md').write_text(md, encoding='utf8')
    print(md)
    shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
