"""Stress tests for the dictionary-driven inference path.

The platform's three fixed cases are unseen. This probe throws *differently worded*
dictionaries and tables at `plan_from_case` to find wording that breaks the
inference, so those cases can be hardened before the next scoring window.

    python -B tests/probe_inference.py

Prints PASS/FAIL per probe; exit 0 if every probe produced a usable plan.
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

from plan_from_case import plan_from_case_files  # noqa: E402

PROBES = []


def probe(name, table_csv, dictionary_text, dictionary_name='dictionary.md', expect_metrics=None):
    PROBES.append((name, table_csv, dictionary_text, dictionary_name, expect_metrics))


# 1. English-worded dictionary
probe('english wording', 'id,temp,unit\n1,300,K\n',
      'Column temp is the mean temperature; target unit C; allowed range [0, 100]. '
      'K subtract 273.15. C same.\n', expect_metrics=['temp'])

# 2. Range stated with Chinese 区间 and a colon
probe('range with colon', 'id,conc,unit\n1,5,mg/L\n',
      'conc 为浓度，目标 mg/L，区间：[0, 1000]。\n', expect_metrics=['conc'])

# 3. Unit conversion stated as multiply
probe('multiply conversion', 'id,share,scale\n1,0.5,fraction\n',
      'share 为占比，目标 %，范围 [0,100]，scale 为 fraction 时乘 100，% 不变。\n',
      expect_metrics=['share'])

# 4. No unit column at all
probe('no unit column', 'id,weight\n1,3\n',
      'weight 为重量，单位 kg，范围 [0,10]。\n', expect_metrics=['weight'])

# 5. Dictionary with headings, prose, no "目标"/"target" word
probe('prose only', 'id,x\n1,2.5\n',
      '# 数据字典\n\n- x 表示长度。\n- 范围 0 到 10。\n- 单位 mm。\n', expect_metrics=['x'])

# 6. Two metrics in one rule block sharing one unit column
probe('two metrics one block', 'id,a,b,unit\n1,10,2,K\n',
      'A1. a 为均值，目标 C，允许 [-50,80]。\nB1. b 为标准差，目标 C，范围 [0,25]。\n'
      'K 的绝对温度减 273.15。\n', expect_metrics=['a', 'b'])

# 7. Column names with spaces / dots
probe('odd column names', 'Row ID,"Temp (C)",Units\n1,20.5,K\n',
      '"Temp (C)" 为温度均值，目标 C，允许 [-50,80]。K 减 273.15。\n',
      expect_metrics=['Temp (C)'])


def run():
    failures = []
    for name, table_csv, dictionary_text, dictionary_name, expect in PROBES:
        with tempfile.TemporaryDirectory() as td:
            with open(os.path.join(td, 'table.csv'), 'w', encoding='utf-8', newline='') as fh:
                fh.write(table_csv)
            with open(os.path.join(td, dictionary_name), 'w', encoding='utf-8') as fh:
                fh.write(dictionary_text)
            case = {'case_id': name, 'data': 'table.csv', 'dictionary': dictionary_name}
            try:
                plan, notes = plan_from_case_files(case, td)
            except Exception as exc:  # noqa: BLE001
                print('FAIL %-24s raised %s: %s' % (name, type(exc).__name__, exc))
                failures.append(name)
                continue
            if plan is None:
                print('FAIL %-24s no plan derived. notes=%s' % (name, notes[:2]))
                failures.append(name)
                continue
            got = list(plan.get('metrics', {}))
            ok = True
            if expect:
                for e in expect:
                    if e not in got:
                        ok = False
            print('%s %-24s metrics=%s' % ('PASS' if ok else 'FAIL', name, got))
            if not ok:
                failures.append(name)
            # show the inferred rule for the first metric
            for m in got:
                r = plan['metrics'][m]
                print('        %s: target=%r units=%r bounds=%r' %
                      (m, r.get('target'), r.get('units'), r.get('bounds')))
    print()
    if failures:
        print('%d/%d probes failed: %s' % (len(failures), len(PROBES), failures))
        return 1
    print('all %d probes produced a usable plan' % len(PROBES))
    return 0


if __name__ == '__main__':
    sys.exit(run())