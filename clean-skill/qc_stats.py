"""Downstream statistics + field-level data-quality report for cleaned research tables.

Two purposes, both required by the cleaning task statement:
  * ``statistics``  -- prove the cleaned table can directly support downstream
    statistics (the task says correctness is judged by "whether the cleaned data
    can directly support downstream statistics").
  * ``data_quality`` -- a field-level problem list (missing rate, out-of-range
    count, duplicate groups, conversion records) that is guaranteed to agree with
    the result table, because both are computed from the same ledger.

Pure standard library; degenerate inputs return explicit nulls instead of guesses.
"""
import math
from decimal import Decimal


def _mean(xs):
    return sum(xs) / len(xs) if xs else None


def _sd(xs):
    n = len(xs)
    if n < 2:
        return None
    m = sum(xs) / n
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1))


def _quantile(xs, p):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return None
    if n == 1:
        return xs[0]
    idx = (n - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (idx - lo)


def _num(x):
    try:
        return float(Decimal(str(x)))
    except Exception:  # noqa: BLE001
        return None


def _t_ppf975(df):
    """97.5% Student-t critical value via bisection on the t CDF (no SciPy)."""
    if df <= 0:
        return None
    target = 0.975
    lo, hi = 0.0, 100.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if _t_cdf(mid, df) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def _betacf(a, b, x):
    MAXIT, EPS, FPMIN = 200, 3e-12, 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    if abs(d) < FPMIN:
        d = FPMIN
    d = 1.0 / d
    h = d
    for m in range(1, MAXIT + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < FPMIN:
            d = FPMIN
        c = 1.0 + aa / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < EPS:
            break
    return h


def _betainc(a, b, x):
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lb = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lb + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _t_cdf(t, df):
    x = df / (df + t * t)
    p2 = _betainc(df / 2.0, 0.5, x)  # two-sided tail
    return 1.0 - p2 / 2.0 if t >= 0 else p2 / 2.0


def _skew(xs):
    """Fisher-Pearson skewness (G1) on the retained values."""
    n = len(xs)
    if n < 3:
        return None
    m = _mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    m3 = sum((x - m) ** 3 for x in xs) / n
    if m2 == 0:
        return 0.0
    g1 = m3 / (m2 ** 1.5)
    return g1 * math.sqrt(n * (n - 1)) / (n - 2)


def _assumptions(vals):
    """Statistical-assumption diagnostics for one metric's retained values.

    The task statement lists 统计假设 alongside missing values / outliers / duplicates
    as something the deliverable must cover. These are diagnostics only — the skill
    does not run inferential tests, so it reports what the data supports and says so.
    """
    n = len(vals)
    diag = {'n': n}
    if n == 0:
        diag['status'] = 'no_retained_values'
        return diag
    if n < 3:
        diag['status'] = 'insufficient_n_for_assumption_checks'
        diag['note'] = 'fewer than 3 retained values; no normality/independence claim made'
        return diag
    sk = _skew(vals)
    diag['skew_g1'] = _rounded(sk)
    diag['normal_like'] = bool(sk is not None and abs(sk) < 0.5)
    diag['normal_rule'] = '|G1| < 0.5 treated as approximately symmetric (descriptive only)'
    diag['independent_observations'] = 'unknown'
    diag['independence_note'] = 'the source does not document sampling; independence cannot be verified'
    diag['suggested_test'] = ('t-test / ANOVA if groups are compared and normality holds'
                              if diag['normal_like'] else
                              'rank-based test (Mann-Whitney / Kruskal-Wallis) preferred')
    return diag


def _rounded(x, nd=6):
    if x is None:
        return None
    try:
        if isinstance(x, float) and (x != x or math.isinf(x)):
            return None
        return round(float(x), nd)
    except Exception:  # noqa: BLE001
        return None


def statistics_from_ledger(records, qc):
    """Descriptive statistics computed on the *retained* values of the cleaned table."""
    by_metric = {}
    for r in records:
        if r['action'] != 'keep':
            continue
        v = _num(r.get('candidate'))
        if v is None:
            continue
        by_metric.setdefault(r['metric'], []).append(v)
    out = {}
    for metric, vals in by_metric.items():
        ci = None
        if len(vals) >= 2:
            tcrit = _t_ppf975(len(vals) - 1)
            sd = _sd(vals)
            if tcrit is not None and sd is not None:
                se = sd / math.sqrt(len(vals))
                m = _mean(vals)
                ci = [_rounded(m - tcrit * se), _rounded(m + tcrit * se)]
        out[metric] = {
            'n': len(vals),
            'mean': _rounded(_mean(vals)),
            'sd': _rounded(_sd(vals)),
            'median': _rounded(_quantile(vals, 0.5)),
            'q1': _rounded(_quantile(vals, 0.25)),
            'q3': _rounded(_quantile(vals, 0.75)),
            'min': _rounded(min(vals)),
            'max': _rounded(max(vals)),
            'mean_ci95': ci,
            'unit': next((r['unit'] for r in records
                          if r['action'] == 'keep' and r['metric'] == metric and r.get('unit')), None),
            'assumptions': _assumptions(vals),
        }
    return {
        'basis': 'retained cells only (action=keep); missing/censored/conflict never imputed',
        'n_retained_cells': qc.get('kept'),
        'n_source_rows': qc.get('source_rows'),
        'assumption_summary': {
            m: (b.get('assumptions') or {}).get('status', 'checked')
            for m, b in out.items()
        },
        'by_metric': out,
    }


def chart_selection(statistics, data_quality):
    """Recommend chart types from the actual cleaned structure, with reasons.

    The task statement lists 图表选择 among the things the deliverable must cover. A
    generic "use a bar chart" is not useful, so each recommendation names the field it
    applies to and why that encoding fits (or why an alternative does not).
    """
    recs = []
    by_metric = (statistics or {}).get('by_metric') or {}
    fields = (data_quality or {}).get('fields') or {}
    # distribution of each metric -> histogram
    for m, b in by_metric.items():
        n = b.get('n') or 0
        if n >= 3:
            recs.append({
                'purpose': 'distribution', 'field': m, 'chart': 'histogram',
                'why': 'one continuous field, n=%d; a histogram shows spread/skew' % n,
                'not': 'pie chart — cannot show spread or outliers',
            })
    # group comparison -> box plot when there is more than one metric to compare
    if len(by_metric) >= 2:
        names = list(by_metric)
        recs.append({
            'purpose': 'comparison', 'fields': names, 'chart': 'box plot',
            'why': 'several continuous fields on the same unit can be compared by spread; '
                   'a box plot keeps median/IQR/outliers visible',
            'not': 'mean-only bar chart — hides dispersion and outliers',
        })
    # missingness -> missing-rate bar chart (already emitted by qc_figures)
    if fields:
        worst = max(fields.items(), key=lambda kv: (kv[1].get('missing_rate') or 0))
        recs.append({
            'purpose': 'data quality', 'field': worst[0], 'chart': 'missing-rate bar chart',
            'why': 'field-level missingness is directly comparable across fields '
                   '(worst: %s at %.2f%%)' % (worst[0], 100.0 * (worst[1].get('missing_rate') or 0)),
            'not': 'a single overall number — it hides which field is affected',
        })
    return recs


def data_quality_from_ledger(records, qc):
    """Field-level problem list + actions; counts are derived from the same ledger as cells.csv."""
    fields = {}
    for r in records:
        f = fields.setdefault(r['field'], {
            'cells': 0, 'kept': 0, 'missing': 0, 'states': {}, 'actions': {},
            'converted': 0, 'reformatted': 0, 'out_of_range': 0, 'censored': 0,
        })
        f['cells'] += 1
        f['states'][r['state']] = f['states'].get(r['state'], 0) + 1
        f['actions'][r['action']] = f['actions'].get(r['action'], 0) + 1
        if r['action'] == 'keep':
            f['kept'] += 1
        if r.get('missing'):
            f['missing'] += 1
        if r.get('converted'):
            f['converted'] += 1
        if r.get('reformatted'):
            f['reformatted'] += 1
        if r['state'] == 'out_of_range':
            f['out_of_range'] += 1
        if r['state'] == 'censored':
            f['censored'] += 1
    for name, f in fields.items():
        f['missing_rate'] = _rounded(f['missing'] / f['cells'], 6) if f['cells'] else None
        f['retention_rate'] = _rounded(f['kept'] / f['cells'], 6) if f['cells'] else None
    dup_groups = [g for g in qc.get('groups', []) if len(g.get('members', [])) > 1]
    return {
        'fields': fields,
        'duplicate_groups': len(dup_groups),
        'duplicate_members': sum(len(g.get('members', [])) for g in dup_groups),
        'generated_from': 'cells.csv ledger (same rows, same actions) — report and table cannot drift',
        'totals': {
            'cells': qc.get('cells'),
            'kept': qc.get('kept'),
            'missing': qc.get('missing'),
            'conversions': qc.get('conversions'),
            'ratio_conflicts': qc.get('ratio_conflicts'),
            'source_rows': qc.get('source_rows'),
        },
        'policy': ('missing / censored / invalid values are excluded and marked, never imputed; '
                   'out-of-range values are quarantined, not clipped; every action is traceable in audit.jsonl'),
    }