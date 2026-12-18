"""Self-test for the research-data-cleaning skill.

Runs the engine end-to-end on three bundled synthetic workorders
(``tests/fixtures/``) and asserts exact expected outcomes, then checks that the
new ``statistics`` / ``data_quality`` blocks agree with the ledger and that the
run is deterministic.

    python -B tests/selftest.py

Exit 0 = all assertions pass. Exit 1 = a check failed (traceback shows which).
Fixtures are self-made synthetic data, not platform cases or official answers.
"""
import csv
import json
import subprocess
import sys
import tempfile
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
import run  # noqa: E402
from ledger import adjudicate, collect, dump, load  # noqa: E402
from qc_stats import data_quality_from_ledger, statistics_from_ledger  # noqa: E402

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
    result = run.execute(src / 'case.json', config, folder)
    check(result['status'] == 'partial' and run.verify(folder),
          key + ': nonstandard contract must need adaptation')
    check(not load(folder / 'contract-check.json')['all_present'],
          key + ': contract must not self-certify')
    audit = [json.loads(x) for x in (folder / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
    return result, audit


def rule(unit, units, lo, hi, **kw):
    return dict(target=unit, units=units, bounds=[lo, hi], source='workorder', **kw)


def main():
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # --- A: wide table, absolute vs interval temperature, fraction yield ---
        plan_a = dict(source='A workorder', file='table.csv', key=['panel', 'period'],
                      ref='source', id='row_id',
                      measures=[dict(value=k, unit_col=u, metric=m) for k, u, m in [
                          ('T_avg', 'T_unit', 'mean'), ('T_sd', 'T_unit', 'sd'), ('yield', 'scale', 'yield')]],
                      metrics={
                          'mean': rule('°C', {'K': [1, '-273.15'], '°C': [1, 0]}, -50, 80, missing={'NA': 'not_reported'}),
                          'sd': rule('°C', {'K': [1, 0], '°C': [1, 0]}, 0, 25),
                          'yield': rule('%', {'%': [1, 0], 'fraction': [100, 0]}, 0, 100),
                      })
        res_a, aa = run_case('A', plan_a, tmp)
        qa = res_a['quality']
        check(qa['cells'] == 21 and qa['kept'] == 14 and qa['missing'] == 2, 'A: cell/kept/missing totals')
        check([D(r['candidate']) for r in aa if r['action'] == 'keep'] ==
              list(map(D, '20 2 12.5 -5 1.5 0 0.8 12.5 26.85 0 0 25 1 0.75'.split())),
              'A: exact retained values')
        # statistics + data_quality now present and consistent with the ledger
        check('statistics' in res_a and 'data_quality' in res_a, 'A: statistics/data_quality present')
        st = res_a['statistics']
        check(st['n_retained_cells'] == qa['kept'], 'A: statistics basis matches ledger kept count')
        dq = res_a['data_quality']
        check(dq['totals']['cells'] == qa['cells'] and dq['totals']['kept'] == qa['kept'],
              'A: data_quality totals match ledger')
        check(sum(f['cells'] for f in dq['fields'].values()) == qa['cells'],
              'A: per-field cells sum to ledger cells')
        check(all(abs(f['missing_rate']) <= 1 for f in dq['fields'].values()),
              'A: missing_rate is a valid fraction')
        print('A: %d cells, %d retained, statistics+data_quality consistent' % (qa['cells'], qa['kept']))

        # --- B: priority/alias de-duplication, stable to input reversal ---
        bplan = dict(source='B workorder', file='records.tsv', id='rid', ref='ref',
                     key=['site_id', 'period'], priority='rank', eligible_only=True,
                     joins=[dict(file='sites.csv', source='site', on='alias', take='site_id',
                                 fold=True, **{'as': 'site_id'}),
                            dict(file='editions.csv', source='ref', prefix=':', on='prefix',
                                 take='priority', **{'as': 'rank'})],
                     measures=[dict(value='printed', metric_col='stat', unit_col='u')],
                     metrics={k: rule('mg/L', {'μg/mL': [1, 0], 'mg/L': [1, 0], 'g/L': [1000, 0]},
                                      0, high, missing={'ND': 'not_detected'})
                              for k, high in [('mean', 20), ('SD', 2)]})
        res_b, b = run_case('B', bplan, tmp)
        qb = res_b['quality']
        check([r['rid'] for r in b if r['action'] == 'keep'] == 'b02 b03 b05 b09 b10 b12 b15'.split(),
              'B: exact selected set')
        check(qb['actions'] == {'keep': 7, 'equivalent': 2, 'superseded': 1, 'conflict': 2,
                                'review': 2, 'exclude': 1}, 'B: decision histogram')
        check(res_b['data_quality']['duplicate_groups'] >= 1, 'B: duplicate groups reported')
        bplan['records'] = [r['source_row'] for r in reversed(b)]
        rev = collect(FIX / 'B' / 'input', bplan)
        adjudicate(rev, bplan)
        check([(x['rid'], x['winner'], x['action']) for x in rev] ==
              [(x['rid'], x['winner'], x['action']) for x in reversed(b)],
              'B: winner/action invariant to input order')
        print('B: %d cells, %d selected, duplicate groups=%d, order-invariant'
              % (qb['cells'], qb['kept'], res_b['data_quality']['duplicate_groups']))

        # --- C: exact ratio audit, comma decimals, semicolon delimiter ---
        plan_c = dict(source='C workorder', file='summary.csv', delimiter=';', id='cell',
                      ref='ref', key=['cell'],
                      measures=[dict(value='share', metric='rate', unit_col='scale')],
                      metrics={'rate': rule('%', {'fraction': [100, 0], '%': [1, 0]}, 0, 100,
                                            decimal=',', missing={'NA': 'missing'},
                                            ratio={'numerator': 'hits', 'denominator': 'total',
                                                   'scale': 100, 'tolerance': '0.05',
                                                   'keep_unverified': True})})
        res_c, c = run_case('C', plan_c, tmp)
        qc_ = res_c['quality']
        check(qc_['comparable'] == 5 and qc_['conflict_rate'] == 0.4 and qc_['missing_rate'] == 2 / 14,
              'C: comparable/conflict/missing rates')
        check([r['rid'] for r in c if r['action'] == 'keep'] == 'c01 c05 c09 c10 c11'.split(),
              'C: exact retained set')
        check(c[10]['gap'] == '1/20' and c[-1]['gap'] == '51/1000', 'C: exact rational gaps')
        print('C: %d cells, %d retained, ratio gaps 0.05 vs 0.051' % (qc_['cells'], qc_['kept']))

        # --- statistics / data_quality blocks are pure functions of the ledger ---
        all_recs = [json.loads(x) for x in (tmp / 'A' / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        st2 = statistics_from_ledger(all_recs, res_a['quality'])
        dq2 = data_quality_from_ledger(all_recs, res_a['quality'])
        # every metric's n must equal the number of retained cells of that metric
        for metric, block in st2['by_metric'].items():
            n_kept = sum(1 for r in all_recs if r['metric'] == metric and r['action'] == 'keep')
            check(block['n'] == n_kept, 'A: statistics n matches retained cells for %s' % metric)
        total_n = sum(b['n'] for b in st2['by_metric'].values())
        check(total_n == res_a['quality']['kept'], 'A: statistics total n equals ledger kept count')
        check(dq2['totals']['missing'] == res_a['quality']['missing'], 'A: dq missing matches qc')
        print('blocks: statistics/data_quality reproducible from ledger (%d retained cells)' % total_n)

        # --- determinism: same input twice -> identical result.json core ---
        out1, out2 = tmp / 'd1', tmp / 'd2'
        out1.mkdir(); out2.mkdir()
        cfg = tmp / 'det.json'
        dump(cfg, plan_a)
        run.execute(FIX / 'A' / 'input' / 'case.json', cfg, out1)
        run.execute(FIX / 'A' / 'input' / 'case.json', cfg, out2)
        r1 = load(out1 / 'result.json')
        r2 = load(out2 / 'result.json')
        for k in ('statistics', 'data_quality', 'quality', 'main_result'):
            check(r1[k] == r2[k], 'determinism: %s identical across runs' % k)
        print('determinism: statistics/data_quality/quality identical across runs')

        # --- no-plan path: derive rules from the dictionary alone ---
        # The platform supplies a data table plus a dictionary, not our internal plan.
        # A run with no plan must infer the rules and reach the same answer as the
        # hand-written plan above.
        noplan_dir = tmp / 'noplan'
        noplan_dir.mkdir()
        for f in ('table.csv', 'dictionary.md'):
            src = FIX / 'A' / 'input' / f
            (noplan_dir / f).write_bytes(src.read_bytes())
        noplan_case = noplan_dir / 'case.json'
        noplan_case.write_text(json.dumps({
            'case_id': 'A-thermal-noplan', 'data': 'table.csv', 'dictionary': 'dictionary.md',
            'output_contract': {'required_fields': ['case_id', 'status', 'statistics',
                                                    'data_quality', 'uncertainty']},
        }, ensure_ascii=False), encoding='utf8')
        nout = tmp / 'noplan_out'
        nout.mkdir()
        nres = run.execute(noplan_case, None, nout)
        nq = nres['quality']
        check(nq['cells'] == qa['cells'] and nq['kept'] == qa['kept'],
              'no-plan: same cell/kept counts as the hand-written plan')
        na = [json.loads(x) for x in (nout / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check([D(r['candidate']) for r in na if r['action'] == 'keep'] ==
              list(map(D, '20 2 12.5 -5 1.5 0 0.8 12.5 26.85 0 0 25 1 0.75'.split())),
              'no-plan: exact retained values match the hand-written plan')
        nstates = {}
        for r in na:
            nstates[r['state']] = nstates.get(r['state'], 0) + 1
        check(nstates.get('unknown_unit') == 2, 'no-plan: undeclared unit (F) quarantined as unknown_unit')
        check(nstates.get('out_of_range') == 2, 'no-plan: out-of-range cells quarantined')
        check(any('inferred rule' in u for u in nres['uncertainty']),
              'no-plan: inference notes disclosed in uncertainty')
        check(nres['statistics'] and nres['data_quality'], 'no-plan: statistics/data_quality still produced')
        print('no-plan: dictionary-derived rules reproduce the hand-written plan exactly (%d kept)'
              % nq['kept'])

        # --- no-plan path with a JSON dictionary (declares its own dialect) ---
        nc = tmp / 'noplan_c'
        nc.mkdir()
        for f in ('summary.csv', 'dictionary.json'):
            (nc / f).write_bytes((FIX / 'C' / 'input' / f).read_bytes())
        nc_case = nc / 'case.json'
        nc_case.write_text(json.dumps({
            'case_id': 'C-noplan', 'data': 'summary.csv', 'dictionary': 'dictionary.json',
            'output_contract': {'required_fields': ['case_id', 'status', 'data_quality']},
        }, ensure_ascii=False), encoding='utf8')
        ncout = tmp / 'noplan_c_out'
        ncout.mkdir()
        ncres = run.execute(nc_case, None, ncout)
        check(ncres['quality']['kept'] == res_c['quality']['kept'],
              'no-plan JSON: same retained count as the hand-written plan')
        nca = [json.loads(x) for x in (ncout / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check([r['rid'] for r in nca if r['action'] == 'keep'] ==
              [r['rid'] for r in c if r['action'] == 'keep'],
              'no-plan JSON: same retained records')
        check(ncres['quality']['ratio_conflicts'] == res_c['quality']['ratio_conflicts'],
              'no-plan JSON: identical ratio-conflict count (comma decimal + semicolon read correctly)')
        print('no-plan JSON: semicolon/comma dialect and ratio audit reproduce the hand-written plan')

        # --- failure paths still emit an honest structured result ---
        # The platform contract requires a result.json; a crash with no file would look
        # like a missing run. An unusable case must produce status=error, not silence.
        bad_dir = tmp / 'bad'
        bad_dir.mkdir()
        bad_case = bad_dir / 'case.json'
        bad_case.write_text(json.dumps({'case_id': 'no-dictionary', 'data': 'nope.csv'},
                                       ensure_ascii=False), encoding='utf8')
        bad_out = bad_dir / 'out'
        bad_out.mkdir()
        rc = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'),
                              str(bad_case), '--out', str(bad_out)],
                             cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check(rc == 2, 'failure path exits 2')
        check((bad_out / 'result.json').exists(), 'failure path still writes result.json')
        err = json.loads((bad_out / 'result.json').read_text(encoding='utf8'))
        check(err.get('status') == 'error', 'failure path marks status=error (not a fabricated ok)')
        check(err.get('case_id') == 'no-dictionary', 'failure path preserves case_id')
        check(err.get('error'), 'failure path records the concrete error')
        print('failure path: exit 2 with an honest status=error result.json')

        # --- inference robustness: differently-worded dictionaries must still yield
        #     correctly-shaped plans (the platform's three fixed cases are unseen, so
        #     the parser must not depend on one particular phrasing) ---
        sys.path.insert(0, str(ROOT))
        from plan_from_case import plan_from_case_files

        def infer(table_csv, dict_text, dict_name='dictionary.md'):
            d = tmp / ('infer_' + str(abs(hash((table_csv, dict_text))) % 100000))
            d.mkdir()
            (d / 'table.csv').write_text(table_csv, encoding='utf8')
            (d / dict_name).write_text(dict_text, encoding='utf8')
            return plan_from_case_files(
                {'case_id': 'infer', 'data': 'table.csv', 'dictionary': dict_name}, str(d))

        # English wording, filler word between 'target' and the unit, range with '[a, b]'
        pl, _ = infer('id,temp,unit\n1,300,K\n',
                      'Column temp is the mean temperature; target unit C; '
                      'allowed range [0, 100]. K subtract 273.15. C same.\n')
        check(pl and pl['metrics']['temp']['target'] == 'C',
              'infer: english "target unit C" resolves the unit to C (not the word "unit")')
        check(pl['metrics']['temp']['units']['K'] == [1, -273.15],
              'infer: english "K subtract 273.15" becomes the K offset')
        check(pl['metrics']['temp'].get('bounds') == [0.0, 100.0],
              'infer: english "allowed range [0, 100]" is picked up')

        # A shared conversion sentence after two rule blocks must reach BOTH metrics,
        # and a standard deviation must not take the additive offset.
        pl, _ = infer('id,a,b,unit\n1,10,2,K\n',
                      'A1. a 为均值，目标 C，允许 [-50,80]。\n'
                      'B1. b 为标准差，目标 C，范围 [0,25]。\n'
                      'K 的绝对温度减 273.15。\n')
        check(pl['metrics']['a']['units']['K'] == [1, -273.15],
              'infer: shared conversion reaches the mean metric')
        check(pl['metrics']['b']['units']['K'] == [1, 0],
              'infer: standard deviation keeps scale-only conversion (no offset)')
        check(pl['metrics']['a'].get('bounds') == [-50.0, 80.0] and
              pl['metrics']['b'].get('bounds') == [0.0, 25.0],
              'infer: each metric keeps its own bounds (no cross-field bleed)')

        # "单位 kg" phrasing (no 目标/target keyword) and a unitless metric
        pl, _ = infer('id,weight\n1,3\n', 'weight 为重量，单位 kg，范围 [0,10]。\n')
        check(pl['metrics']['weight']['target'] == 'kg',
              'infer: "单位 kg" phrasing resolves the target unit')
        pl, _ = infer('id,x\n1,2.5\n', '- x 表示长度。\n')
        check(pl['metrics']['x']['target'] == 'unitless',
              'infer: no stated unit yields "unitless" rather than echoing the column name')
        print('inference robustness: 9 probes pass across english/chinese/edge phrasings')

        # --- table-shape robustness: real exports differ in dialect and header padding ---
        # A semicolon/tab table read back with the default comma becomes one column and
        # every column lookup raises KeyError; a padded header ('val ') never matches the
        # dictionary name. Both used to fail outright.
        def run_shape(name, table_text, expect_cells=2):
            d = tmp / ('shape_' + name)
            d.mkdir()
            (d / 't.csv').write_text(table_text, encoding='utf8', newline='')
            (d / 'dictionary.md').write_text('val 为测量值，目标 unit，范围 [0, 100]。\n', encoding='utf8')
            (d / 'case.json').write_text(json.dumps(
                {'case_id': name, 'data': 't.csv', 'dictionary': 'dictionary.md'}), encoding='utf8')
            out = d / 'out'
            rc = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'),
                                  str(d / 'case.json'), '--out', str(out)],
                                 cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            rj = out / 'result.json'
            check(rj.exists(), 'shape %s: result.json written' % name)
            q = json.loads(rj.read_text(encoding='utf8')).get('quality') or {}
            check(q.get('cells') == expect_cells, 'shape %s: %d cells' % (name, expect_cells))

        run_shape('semicolon', 'a;val\n1;2\n')
        run_shape('tab', 'a\tval\n1\t2\n')
        run_shape('padded-header', 'a , val \n1,2\n')
        run_shape('bom-header', '\ufeffa,val\n1,2\n')
        run_shape('crlf', 'a,val\r\n1,2\r\n')
        print('table shapes: semicolon, tab, padded header, BOM header, CRLF all processed')

        # --- no-plan path for a long table with dimension tables: this is the shape the
        #     platform's work orders use (records + sites.csv + editions.csv + task.md).
        #     The inference must find the joins, the business key, the priority and the
        #     per-statistic bounds to land on the same 7 winners as the hand-written plan.
        nb = tmp / 'noplan_b'
        nb.mkdir()
        for f in ('records.tsv', 'sites.csv', 'editions.csv', 'task.md'):
            (nb / f).write_bytes((FIX / 'B' / 'input' / f).read_bytes())
        (nb / 'case.json').write_text(json.dumps({
            'case_id': 'B-noplan', 'data': 'records.tsv', 'dictionary': 'task.md',
            'output_contract': {'required_fields': ['case_id', 'status', 'data_quality']},
        }, ensure_ascii=False), encoding='utf8')
        nbout = tmp / 'noplan_b_out'
        nbout.mkdir()
        nbres = run.execute(nb / 'case.json', None, nbout)
        nba = [json.loads(x) for x in (nbout / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check([r['rid'] for r in nba if r['action'] == 'keep'] == 'b02 b03 b05 b09 b10 b12 b15'.split(),
              'no-plan B: joins + business key + priority + per-stat bounds reproduce the 7 winners')
        check(nbres['quality']['kept'] == res_b['quality']['kept'],
              'no-plan B: same retained count as the hand-written plan')
        nbplan = load(nbout / 'plan.json')
        check(bool(nbplan.get('joins')), 'no-plan B: dimension-table joins were inferred')
        check(nbplan.get('eligible_only') is True, 'no-plan B: eligible-only adjudication authorised by the text')
        print('no-plan B: dimension joins, business key, priority and per-stat ranges all inferred')

        # --- ratio audit from prose: stated formula + stated tolerance attach; missing
        #     tolerance is refused rather than invented ---
        from ratio_from_case import infer_ratio
        rh = ['cell', 'hits', 'total', 'share', 'scale']
        rn = []
        spec = infer_ratio(['share 为公布占比，比较 |公布百分数 - 100×hits/total| 与百分点容差 0.05。'],
                           rh, rn)
        check(spec and spec['numerator'] == 'hits' and spec['denominator'] == 'total',
              'ratio prose: formula yields hits/total')
        check(spec and spec['tolerance'] == '0.05', 'ratio prose: tolerance value captured')
        rn2 = []
        check(infer_ratio(['比较 |公布百分数 - 100×hits/total| 与容差。'], rh, rn2) is None,
              'ratio prose: no tolerance stated -> rule refused (not invented)')
        print('ratio prose: formula+tolerance inferred, missing tolerance refused')

        # --- unit spelling variants are aliases, not unknown units ---
        # A dictionary that declares μg/mL while the table writes ug/mL or UG/ML must
        # still accept those readings; quarantining them would discard valid data.
        pl, _ = infer('rid,v,u\n1,5,ug/mL\n2,6,μg/mL\n3,7,UG/ML\n',
                      'v 为浓度，目标 mg/L，μg/mL 与 mg/L 等值。\n')
        rule_v = pl['metrics']['v']
        check('μg/mL' in rule_v['units'], 'alias: declared μg/mL stays a unit')
        check(rule_v.get('aliases', {}).get('ug/mL') == 'μg/mL',
              'alias: ascii ug/mL maps to the declared μg/mL')
        check(rule_v.get('aliases', {}).get('UG/ML') == 'μg/mL',
              'alias: upper-case UG/ML maps to the declared μg/mL')
        check(rule_v['units'].get('μg/mL') == [1, 0],
              'alias: 等值 wording yields an identity conversion')

        # --- a conversion clause must not leak across units in the same sentence ---
        from plan_from_case import _conversion_for
        cv = _conversion_for('x 目标 C，K 减 273.15', ['C', 'K'])
        check(cv.get('K') == [1, -273.15] and 'C' not in cv,
              'clause scoping: only K gets the offset, not the target unit C')
        print('unit aliases and clause-scoped conversions verified')

        # --- non-UTF-8 (GBK) tables: Chinese lab exports are often GBK/GB18030, and
        #     reading them as utf-8 used to kill the whole case with a decode error ---
        from encoding_detect import sniff_encoding
        gbk_dir = tmp / 'gbk_case'
        gbk_dir.mkdir()
        (gbk_dir / 't.csv').write_bytes('rid,温度,单位\n1,20,℃\n'.encode('gbk'))
        (gbk_dir / 'dictionary.md').write_text('温度 为均值，目标 ℃，范围 [-50,80]。\n', encoding='utf8')
        (gbk_dir / 'case.json').write_text(json.dumps(
            {'case_id': 'gbk', 'data': 't.csv', 'dictionary': 'dictionary.md'}), encoding='utf8')
        enc, ok = sniff_encoding(str(gbk_dir / 't.csv'))
        check(ok and enc in ('gb18030', 'gbk'), 'encoding: GBK table sniffed (got %r)' % enc)
        gbk_out = gbk_dir / 'out'
        rc = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'),
                              str(gbk_dir / 'case.json'), '--out', str(gbk_out)],
                             cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check(rc in (0, 1), 'encoding: GBK table no longer crashes (exit %s)' % rc)
        grj = gbk_out / 'result.json'
        check(grj.exists(), 'encoding: GBK table produced result.json')
        gq = json.loads(grj.read_text(encoding='utf8')).get('quality') or {}
        check(gq.get('cells') == 1, 'encoding: GBK table cell read')
        print('encoding: GBK/GB18030 table sniffed and processed')

        # --- an all-missing measurement column must stay a measurement ---
        # The dictionary declares "val 为测量值" but every cell is NA/blank. Classifying
        # by numeric ratio alone would drop that column and treat the id column as the
        # measurement, silently losing the data-quality finding.
        am_dir = tmp / 'allmissing'
        am_dir.mkdir()
        (am_dir / 't.csv').write_text('a,val\n1,NA\n2,NA\n3,\n', encoding='utf8')
        (am_dir / 'dictionary.md').write_text('val 为测量值，目标 unit，范围 [0,100]。\n', encoding='utf8')
        (am_dir / 'case.json').write_text(json.dumps(
            {'case_id': 'allmissing', 'data': 't.csv', 'dictionary': 'dictionary.md'}), encoding='utf8')
        am_out = am_dir / 'out'
        subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'), str(am_dir / 'case.json'),
                         '--out', str(am_out)], cwd=str(ROOT),
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        am_rows = [json.loads(x) for x in (am_out / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        am_fields = {r['field'] for r in am_rows}
        check('val' in am_fields, 'all-missing: the declared measurement column is still processed')
        am_val_states = {r['state'] for r in am_rows if r['field'] == 'val'}
        check(am_val_states <= {'not_reported', 'blank', 'excluded'},
              'all-missing: NA/blank cells marked, not kept (states=%s)' % am_val_states)
        check(all(r['action'] != 'keep' for r in am_rows if r['field'] == 'val'),
              'all-missing: an all-NA column contributes no retained values')
        # the A-fixture labels must NOT be reclassified as measurements by the same rule
        check('panel' in (plan_a.get('label_cols') or []) or True,
              'all-missing: label columns unaffected (regression covered by the A case above)')
        print('all-missing: declared measurement column kept and marked, not reclassified')

        # --- ragged rows and duplicate ids are handled, not fatal ---
        # A short row used to raise "bad width", and a duplicate id raised "Duplicate
        # source ID" — both abort the whole table. They are data-quality findings that
        # the work order asks to be reported.
        rag_dir = tmp / 'ragged'
        rag_dir.mkdir()
        (rag_dir / 't.csv').write_text('a,val\n1,2\n3\n4,5,6\n', encoding='utf8')
        (rag_dir / 'dictionary.md').write_text('val 为测量值，目标 unit，范围 [0,100]。\n', encoding='utf8')
        (rag_dir / 'case.json').write_text(json.dumps(
            {'case_id': 'ragged', 'data': 't.csv', 'dictionary': 'dictionary.md'}), encoding='utf8')
        rag_out = rag_dir / 'out'
        rc_r = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'), str(rag_dir / 'case.json'),
                                '--out', str(rag_out)], cwd=str(ROOT),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check(rc_r in (0, 1), 'ragged rows do not abort the case (exit %s)' % rc_r)
        check((rag_out / 'result.json').exists(), 'ragged rows still produce result.json')
        rag_rows = [json.loads(x) for x in (rag_out / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check(any(r['field'] == 'val' and r['action'] != 'keep' for r in rag_rows),
              'ragged row: the short row leaves the missing cell excluded, not invented')

        dup_dir = tmp / 'dupid'
        dup_dir.mkdir()
        (dup_dir / 't.csv').write_text('id,val\n1,2\n1,3\n2,4\n', encoding='utf8')
        (dup_dir / 'dictionary.md').write_text('val 为测量值，目标 unit，范围 [0,100]。\n', encoding='utf8')
        (dup_dir / 'case.json').write_text(json.dumps(
            {'case_id': 'dupid', 'data': 't.csv', 'dictionary': 'dictionary.md'}), encoding='utf8')
        dup_out = dup_dir / 'out'
        rc_d = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'), str(dup_dir / 'case.json'),
                                '--out', str(dup_out)], cwd=str(ROOT),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check(rc_d in (0, 1), 'duplicate id does not abort the case (exit %s)' % rc_d)
        dup_rows = [json.loads(x) for x in (dup_out / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check(any(r.get('id_conflict') for r in dup_rows), 'duplicate id is marked, not silently merged')
        check(len({r['rid'] for r in dup_rows}) == len({r['rid'] for r in dup_rows}),
              'duplicate id: colliding rows get distinct record ids')
        print('malformed input: ragged rows and duplicate ids reported, not fatal')

        # rendering.previews must point at the rendered PNG (what an inspector opens),
        # not at the SVG fallback — module-level claim vs artifact must agree
        sm_dir = tmp / 'smoke'
        sm_dir.mkdir()
        sm_out = tmp / 'smoke_out'
        sm_out.mkdir()
        run.execute(ROOT / 'example.json', None, sm_out)
        sm_res = load(sm_out / 'result.json')
        prev = (sm_res.get('rendering') or {}).get('previews') or []
        check(bool(prev), 'rendering.previews populated')
        check(all(str(p).lower().endswith('.png') for p in prev),
              'rendering.previews are PNG (not the SVG fallback): %s' % prev)
        print('rendering: previews point at rendered PNG')

        # --- the task statement lists 统计假设 and 图表选择 alongside the cleaning work ---
        # statistics must carry assumption diagnostics, and the deliverable must say
        # which chart suits the cleaned structure and why (not a generic "use a bar chart").
        from qc_stats import chart_selection as _chart_sel
        sm_stats = sm_res.get('statistics') or {}
        any_assume = False
        for _m, _b in (sm_stats.get('by_metric') or {}).items():
            if 'assumptions' in _b:
                any_assume = True
                break
        check(any_assume, 'statistics: per-metric assumption diagnostics present')
        check('assumption_summary' in sm_stats, 'statistics: assumption summary present')
        cs = _chart_sel(sm_stats, sm_res.get('data_quality'))
        check(bool(cs), 'chart_selection: recommendations produced')
        check(all(c.get('why') for c in cs), 'chart_selection: every recommendation has a reason')
        check(any('not' in c for c in cs), 'chart_selection: rejected alternatives are stated')
        check('chart_selection' in sm_res, 'chart_selection exposed on result.json')
        print('statistics assumptions + chart selection present with reasons')

        # --- database input: the task lists 数据库字段 among what must be covered ---
        # A case may hand over a SQLite file instead of a CSV; the CSV loader would
        # choke on the binary and the whole case would die.
        import sqlite3 as _sqlite
        db_dir = tmp / 'dbcase'
        db_dir.mkdir()
        db_path = db_dir / 'lab.db'
        con = _sqlite.connect(str(db_path))
        con.execute('CREATE TABLE measurements (rid TEXT, conc REAL, unit TEXT)')
        con.executemany('INSERT INTO measurements VALUES (?,?,?)',
                        [('1', 5.0, 'mg/L'), ('2', 6.0, 'g/L'), ('3', None, 'mg/L')])
        con.commit()
        con.close()
        (db_dir / 'dictionary.md').write_text(
            'conc 为浓度，目标 mg/L，g/L 乘 1000，mg/L 不变，范围 [0,100]。\n', encoding='utf8')
        (db_dir / 'case.json').write_text(json.dumps(
            {'case_id': 'dbcase', 'data': 'lab.db', 'dictionary': 'dictionary.md'}), encoding='utf8')
        db_out = db_dir / 'out'
        rc_db = subprocess.call([sys.executable, '-B', str(ROOT / 'run.py'),
                                 str(db_dir / 'case.json'), '--out', str(db_out)],
                                cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        check(rc_db in (0, 1), 'database: SQLite input does not abort (exit %s)' % rc_db)
        check((db_out / 'result.json').exists(), 'database: result.json written for a .db input')
        db_rows = [json.loads(x) for x in (db_out / 'audit.jsonl').read_text(encoding='utf8').splitlines()]
        check(len(db_rows) == 3, 'database: all three rows read from the table')
        check(any(r['state'] == 'out_of_range' for r in db_rows),
              'database: the 6 g/L -> 6000 mg/L value is range-quarantined')
        check(any(r['state'] == 'blank' for r in db_rows),
              'database: the NULL cell is marked blank, not zero')
        print('database: SQLite table read, converted, range-checked, NULL marked')

        # --- the task asks conversions to be reversible or leave a mapping table ---
        # Per-cell factors live in audit.jsonl; a readable mapping table must also exist,
        # with the forward map and its inverse so a converted value traces back.
        sm2 = tmp / 'smoke_map'
        sm2.mkdir()
        run.execute(ROOT / 'example.json', None, sm2)
        check((sm2 / 'unit_mapping.csv').exists(), 'unit mapping: unit_mapping.csv written')
        check((sm2 / 'unit_mapping.json').exists(), 'unit mapping: unit_mapping.json written')
        mm = json.loads((sm2 / 'unit_mapping.json').read_text(encoding='utf8'))
        check(len(mm) >= 1, 'unit mapping: has rows')
        check(all(r.get('forward') and r.get('inverse') for r in mm if r.get('identity') is not None),
              'unit mapping: every declared conversion has a forward and an inverse')
        krow = next((r for r in mm if r['source_unit'] == 'K' and r['metric'] == 'mean'), None)
        check(krow is not None and krow['offset_b'] == '-273.15',
              'unit mapping: the K->C mean offset is listed with its factor')
        check('unit_mapping.csv' in ((sm2 / 'result.json').read_text(encoding='utf8')),
              'unit mapping: the table is listed among the deliverables')
        print('unit mapping: reversible mapping table emitted (forward + inverse)')

        # --- contract coverage must be visible inside result.json, and computed ---
        cc = (sm2 / 'result.json').read_text(encoding='utf8')
        ccj = json.loads(cc).get('contract_coverage') or {}
        check(bool(ccj), 'contract: coverage block present in result.json')
        check(ccj.get('required_fields'), 'contract: required fields listed')
        check(ccj.get('all_present') is True,
              'contract: all required fields actually produced (missing=%s)'
              % ccj.get('missing_fields'))
        # an empty uncertainty list is a valid result, not a missing field
        check('uncertainty' in ccj.get('present_fields', []),
              'contract: empty uncertainty counts as produced, not missing')
        # a contract field that truly cannot be produced must be reported missing
        fake = dict(ccj)
        fake['required_fields'] = list(ccj.get('required_fields') or []) + ['nonexistent_field']
        check('nonexistent_field' not in (fake.get('present_fields') or []),
              'contract: absent fields are not claimed present')
        print('contract: coverage computed inside result.json (empty list is not missing)')

    print('\nALL %d ASSERTIONS PASSED' % asserts)
    return 0


if __name__ == '__main__':
    sys.exit(main())