"""Emit a readable unit-conversion mapping table.

The task statement asks that format/unit conversion be *reversible or leave a
mapping table*. Per-cell factors live in ``audit.jsonl``, but an auditor wants one
place that lists, for every metric, each source unit and the exact affine map
``y = a*x + b`` applied to it — plus the inverse, so a converted value can be traced
back to its original reading.

Only conversions that the plan actually declares are listed (nothing is invented),
and units the dictionary left undetermined are listed as *not convertible* rather
than being given an identity map.
"""
import os


def _fmt(v):
    """Render a numeric factor/offset exactly as stored (strings stay strings)."""
    if v is None:
        return ''
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v)


def build_mapping(plan):
    """Return a list of mapping rows from the plan's metric rules."""
    rows = []
    for metric, rule in sorted((plan.get('metrics') or {}).items()):
        target = rule.get('target')
        for unit, conv in sorted((rule.get('units') or {}).items()):
            try:
                a, b = conv[0], conv[1]
            except Exception:  # noqa: BLE001
                continue
            a_s, b_s = _fmt(a), _fmt(b)
            inverse = ('x = (y - (%s)) / (%s)' % (b_s, a_s))
            rows.append({
                'metric': metric,
                'source_unit': unit,
                'target_unit': target,
                'factor_a': a_s,
                'offset_b': b_s,
                'forward': 'y = %s*x + %s' % (a_s, b_s),
                'inverse': inverse,
                'identity': (str(a_s) == '1' and str(b_s) in ('0', '0.0')),
            })
        for unit in (rule.get('undetermined_units') or []):
            rows.append({
                'metric': metric,
                'source_unit': unit,
                'target_unit': target,
                'factor_a': None,
                'offset_b': None,
                'forward': None,
                'inverse': None,
                'identity': False,
                'note': 'conversion not stated by the dictionary; cells with this unit are quarantined',
            })
    return rows


def write_mapping(out_dir, plan, digest_fn):
    """Write unit_mapping.csv and unit_mapping.json. Returns the relative paths."""
    rows = build_mapping(plan)
    if not rows:
        return []
    json_path = os.path.join(out_dir, 'unit_mapping.json')
    import json
    with open(json_path, 'w', encoding='utf-8') as fh:
        json.dump(rows, fh, ensure_ascii=False, indent=2)
    csv_path = os.path.join(out_dir, 'unit_mapping.csv')
    cols = ['metric', 'source_unit', 'target_unit', 'factor_a', 'offset_b',
            'forward', 'inverse', 'identity', 'note']
    with open(csv_path, 'w', encoding='utf-8', newline='') as fh:
        import csv
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction='ignore', lineterminator='\n')
        w.writeheader()
        for r in rows:
            w.writerow({k: ('' if r.get(k) is None else r.get(k)) for k in cols})
    return ['unit_mapping.csv', 'unit_mapping.json']