"""Bundled self-test for LedgerLab.

Runs the engine end-to-end on three small, original synthetic workorders that
ship in ``tests/fixtures/`` and asserts the exact expected outcome for each:
unit conversion with an absolute-vs-interval distinction, exact-ratio checks
with comma decimals, and stable priority/alias de-duplication that is invariant
to input order. Also checks that the contract checker flags a removed nested
field, a wrong type and a tampered cell.

Run with the standard library only:

    python -B tests/selftest.py

Exit code 0 means every assertion passed. Exit code 1 means a check failed and
the traceback shows which one. The fixtures are self-made synthetic data, not
platform cases or official answers.
"""
import csv
import json
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import run  # noqa: E402
from ledger import adjudicate, collect, dump, load  # noqa: E402

FIX = HERE / 'fixtures'
asserts = 0


def check(cond, msg):
    global asserts
    asserts += 1
    if not cond:
        raise AssertionError(msg)


def run_case(key, plan, tmp):
    src = FIX / key / 'input'
    folder = tmp / key
    folder.mkdir()
    config = tmp / (key + '.json')
    plan['source'] = 'task.md'
    dump(config, plan)
    case = src / 'case.json'
    result = run.execute(case, config, folder)
    # A nonstandard contract with an extra required artifact must surface as
    # partial delivery, and the contract checker must report it not fully met.
    check(result['status'] == 'partial' and run.verify(folder), key + ': nonstandard contract must need adaptation')
    check(not load(folder / 'contract-check.json')['all_present'], key + ': contract must not be self-certified')
    audit = [json.loads(x) for x in (folder / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
    return result['quality'], audit


def rule(unit, units, lo, hi, **kw):
    return dict(target=unit, units=units, bounds=[lo, hi], source='workorder', **kw)


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # --- A: wide table, absolute temperature vs interval, fraction yield ---
        plan_a = dict(
            file='table.csv', key=['panel', 'period'], ref='source', id='row_id',
            measures=[dict(value=k, unit_col=u, metric=m) for k, u, m in [
                ('T_avg', 'T_unit', 'mean'), ('T_sd', 'T_unit', 'sd'), ('yield', 'scale', 'yield')]],
            metrics={
                'mean': rule('°C', {'K': [1, '-273.15'], '°C': [1, 0]}, -50, 80, missing={'NA': 'not_reported'}),
                'sd': rule('°C', {'K': [1, 0], '°C': [1, 0]}, 0, 25),
                'yield': rule('%', {'%': [1, 0], 'fraction': [100, 0]}, 0, 100),
            })
        qa, aa = run_case('A', plan_a, tmp)
        check(qa['cells'] == 21 and qa['kept'] == 14 and qa['missing'] == 2, 'A: cell/kept/missing totals')
        check([D(r['candidate']) for r in aa if r['action'] == 'keep'] ==
              list(map(D, '20 2 12.5 -5 1.5 0 0.8 12.5 26.85 0 0 25 1 0.75'.split())),
              'A: exact retained values')
        print('A: %d cells, %d correct survivors (absolute vs interval, fraction scaled)'
              % (qa['cells'], qa['kept']))

        # --- B: priority/alias de-duplication, mixed units, stable to reversal ---
        bplan = dict(
            file='records.tsv', id='rid', ref='ref', key=['site_id', 'period'], priority='rank',
            eligible_only=True,
            joins=[
                dict(file='sites.csv', source='site', on='alias', take='site_id', fold=True, **{'as': 'site_id'}),
                dict(file='editions.csv', source='ref', prefix=':', on='prefix', take='priority', **{'as': 'rank'}),
            ],
            measures=[dict(value='printed', metric_col='stat', unit_col='u')],
            metrics={k: rule('mg/L', {'μg/mL': [1, 0], 'mg/L': [1, 0], 'g/L': [1000, 0]}, 0, high,
                             missing={'ND': 'not_detected'}) for k, high in [('mean', 20), ('SD', 2)]})
        qb, b = run_case('B', bplan, tmp)
        check([r['rid'] for r in b if r['action'] == 'keep'] ==
              'b02 b03 b05 b09 b10 b12 b15'.split(), 'B: exact selected set')
        check(qb['actions'] == {'keep': 7, 'equivalent': 2, 'superseded': 1, 'conflict': 2,
                                'review': 2, 'exclude': 1}, 'B: decision histogram')
        bplan['records'] = [r['source_row'] for r in reversed(b)]
        rev = collect(FIX / 'B' / 'input', bplan)
        adjudicate(rev, bplan)
        check([(x['rid'], x['winner'], x['action']) for x in rev] ==
              [(x['rid'], x['winner'], x['action']) for x in reversed(b)],
              'B: winner/action invariant to input order')
        print('B: %d cells, %d selected, decision histogram stable after reversal' % (qb['cells'], qb['kept']))

        # --- C: exact ratio audit, comma decimals, semicolon delimiter ---
        plan_c = dict(
            file='summary.csv', delimiter=';', id='cell', ref='ref', key=['cell'],
            measures=[dict(value='share', metric='rate', unit_col='scale')],
            metrics={'rate': rule('%', {'fraction': [100, 0], '%': [1, 0]}, 0, 100, decimal=',',
                                  missing={'NA': 'missing'},
                                  ratio={'numerator': 'hits', 'denominator': 'total', 'scale': 100,
                                         'tolerance': '0.05', 'keep_unverified': True})})
        qc, c = run_case('C', plan_c, tmp)
        check(qc['comparable'] == 5 and qc['conflict_rate'] == 0.4 and qc['missing_rate'] == 2 / 14,
              'C: comparable/conflict/missing rates')
        check([r['rid'] for r in c if r['action'] == 'keep'] == 'c01 c05 c09 c10 c11'.split(),
              'C: exact retained set')
        check(c[10]['gap'] == '1/20' and c[-1]['gap'] == '51/1000',
              'C: exact rational gaps (0.05 <= tol < 0.051)')
        print('C: %d cells, %d retained, exact ratio gaps 0.05 vs 0.051' % (qc['cells'], qc['kept']))

        # --- contract checker: removed nested field / wrong type / tampered cell ---
        sample = tmp / 'sample'
        sample.mkdir()
        case = load(ROOT / 'example.json')
        run.execute(ROOT / 'example.json', None, sample)
        check(not run.verify(sample), 'example: verify must pass on a clean run')
        check(run.inspect({'case_id': case['case_id'], 'output_contract': {}}, sample),
              'empty contract must be reported')
        check(run.inspect({'case_id': case['case_id'],
                           'output_contract': {'required_fields': ['new_artifact']}}, sample),
              'unknown required field must be reported')
        case['output_contract'] = {'type': 'object', 'required': ['counts'],
                                   'properties': {'counts': {'type': 'object', 'required': ['retained'],
                                                             'properties': {'retained': {'type': 'integer'}}}}}
        check(not run.inspect(case, sample), 'valid nested contract must pass')
        orig = load(sample / 'result.json')
        for bad in ({}, {'retained': '3'}):
            dump(sample / 'result.json', dict(orig, counts=bad))
            check(run.inspect(case, sample), 'missing/wrong-typed nested field must be reported')
        dump(sample / 'result.json', orig)
        cells = sample / 'cleaned.csv'
        cells.write_text(cells.read_text(encoding='utf8').replace('20.00', '21.00'), encoding='utf8')
        try:
            run.verify(sample)
        except ValueError:
            pass
        else:
            raise AssertionError('tampered cell went undetected')
        print('contract: removed nested field, wrong type and tampered cell all detected')

    print('\nALL %d ASSERTIONS PASSED' % asserts)
    return 0


if __name__ == '__main__':
    sys.exit(main())
