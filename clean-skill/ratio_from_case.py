"""Infer a reported-ratio audit rule from prose (task.md / dictionary.md).

The engine supports `ratio` checks (exact rational comparison of a reported
percentage against numerator/denominator counts). A JSON dictionary carries the
tolerance numerically, but a *markdown* dictionary or a work order states it in
prose:

    "比较 |公布百分数 − 100×hits/total| 与字典中的百分点容差"

If the tolerance value itself lives in a companion dictionary (JSON or prose),
we read it from there. Without a stated tolerance the rule is NOT guessed — the
note says so.
"""
import json
import os
import re

_FORMULA = re.compile(
    r'100\s*[×xX*]\s*([A-Za-z_][A-Za-z0-9_]*)\s*/\s*([A-Za-z_][A-Za-z0-9_]*)')
_TOL_WORDS = re.compile(r'(?:百分点)?容差|tolerance', re.I)
_NUM_NEAR_TOL = re.compile(r'(?:容差|tolerance)[^0-9\n]{0,24}(0?\.\d+|\d+(?:\.\d+)?)')


def _read(path):
    return open(path, encoding='utf-8-sig', errors='replace').read()


def _tolerance_from(texts):
    """Look for a numeric tolerance in the dictionary JSON first, then in prose."""
    for t in texts:
        if not t:
            continue
        # a JSON dictionary may carry tolerance_percentage_points
        m = re.search(r'"tolerance_percentage_points"\s*:\s*"?([0-9]*\.?[0-9]+)"?', t)
        if m:
            return m.group(1)
        m = re.search(r'"tolerance"\s*:\s*"?([0-9]*\.?[0-9]+)"?', t)
        if m:
            return m.group(1)
    for t in texts:
        if not t:
            continue
        m = _NUM_NEAR_TOL.search(t)
        if m:
            return m.group(1)
    return None


def infer_ratio(texts, header, notes):
    """Return a ratio spec dict or None.

    texts: candidate texts in priority order (dictionary, task).
    """
    joined = '\n'.join(t for t in texts if t)
    m = _FORMULA.search(joined)
    if not m:
        return None
    num, den = m.group(1), m.group(2)
    if num not in header or den not in header:
        notes.append('ratio audit: formula mentions %s/%s but those columns are absent' % (num, den))
        return None
    tol = _tolerance_from(texts)
    if tol is None:
        notes.append('ratio audit: numerator/denominator (%s/%s) found but no tolerance was stated; '
                     'rule not invented' % (num, den))
        return None
    if not _TOL_WORDS.search(joined):
        notes.append('ratio audit: tolerance %s found but no tolerance wording; rule not invented' % tol)
        return None
    return {'numerator': num, 'denominator': den, 'scale': 100,
            'tolerance': str(tol), 'keep_unverified': True}


def apply_ratio_to_plan(plan, texts, header, notes):
    """Attach the ratio spec to the percentage-like metric of a plan, if any."""
    spec = infer_ratio(texts, header, notes)
    if not spec:
        return False
    attached = 0
    for name, rule in (plan.get('metrics') or {}).items():
        units = rule.get('units') or {}
        if '%' in units or any('percent' in str(k).lower() or str(k) == '%' for k in units):
            rule['ratio'] = spec
            attached += 1
    if not attached:
        notes.append('ratio audit: no percentage-like metric to attach the rule to')
        return False
    notes.append('ratio audit attached (numerator=%s, denominator=%s, tolerance=%s, exact fractions)'
                 % (spec['numerator'], spec['denominator'], spec['tolerance']))
    return True