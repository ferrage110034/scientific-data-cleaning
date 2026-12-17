"""Pure-standard-library statistics used by the sci-viz skill.

No numpy / scipy dependency: everything is implemented with ``math`` so the skill
runs unchanged in any Python 3.9+ environment. Implementations follow standard
textbook formulas and are unit-checked in ``tests/selftest.py``:

  * descriptive statistics (mean, sd, quartiles, skew G1, kurtosis G2, 95% CI)
  * D'Agostino-Pearson K^2 normality test
  * one-way ANOVA (F) and Kruskal-Wallis H with tie correction
  * Pearson r and Spearman rho
  * Student-t, F and chi-square tail probabilities via the regularized
    incomplete beta / gamma functions
"""
import math

# ---------------------------------------------------------------------------
# Descriptive statistics
# ---------------------------------------------------------------------------

def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else float("nan")


def var_sample(xs):
    """Sample variance (ddof=1)."""
    xs = list(xs)
    n = len(xs)
    if n < 2:
        return 0.0
    m = mean(xs)
    return sum((x - m) ** 2 for x in xs) / (n - 1)


def sd_sample(xs):
    return math.sqrt(var_sample(xs))


def quantile(xs, p):
    """Quartile/percentile with linear interpolation (numpy 'linear' / type 7)."""
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return float("nan")
    if n == 1:
        return xs[0]
    idx = (n - 1) * p
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (idx - lo)


def skew_g1(xs):
    """Fisher-Pearson skewness with the sample-size correction (G1)."""
    xs = list(xs)
    n = len(xs)
    if n < 3:
        return 0.0
    m = mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    m3 = sum((x - m) ** 3 for x in xs) / n
    if m2 == 0:
        return 0.0
    g1 = m3 / (m2 ** 1.5)
    return g1 * math.sqrt(n * (n - 1)) / (n - 2)


def kurt_g2(xs):
    """Excess kurtosis with correction (G2); normal -> 0."""
    xs = list(xs)
    n = len(xs)
    if n < 4:
        return 0.0
    m = mean(xs)
    m2 = sum((x - m) ** 2 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    if m2 == 0:
        return 0.0
    g2 = m4 / (m2 * m2) - 3.0
    return ((n - 1) / ((n - 2) * (n - 3))) * ((n + 1) * g2 + 6)


def mean_ci95(xs):
    """Two-sided 95% confidence interval for the mean using the t distribution."""
    xs = list(xs)
    n = len(xs)
    if n < 2:
        return (float("nan"), float("nan"))
    m = mean(xs)
    se = sd_sample(xs) / math.sqrt(n)
    tcrit = t_ppf(0.975, n - 1)
    return (m - tcrit * se, m + tcrit * se)


# ---------------------------------------------------------------------------
# Special functions: regularized incomplete beta / gamma
# ---------------------------------------------------------------------------

def _betacf(a, b, x):
    """Continued fraction for the incomplete beta function (Numerical Recipes)."""
    MAXIT = 200
    EPS = 3e-12
    FPMIN = 1e-300
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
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


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a,b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbeta = math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
    front = math.exp(lbeta + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def gammainc_lower_series(a, x):
    if x <= 0:
        return 0.0
    ap = a
    s = 1.0 / a
    delta = s
    for _ in range(1000):
        ap += 1
        delta *= x / ap
        s += delta
        if abs(delta) < abs(s) * 1e-14:
            break
    return s * math.exp(-x + a * math.log(x) - math.lgamma(a))


def gammainc_upper_contfrac(a, x):
    FPMIN = 1e-300
    b = x + 1.0 - a
    c = 1.0 / FPMIN
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < FPMIN:
            d = FPMIN
        c = b + an / c
        if abs(c) < FPMIN:
            c = FPMIN
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-14:
            break
    return math.exp(-x + a * math.log(x) - math.lgamma(a)) * h


def gammainc_upper(a, x):
    """Regularized upper incomplete gamma Q(a,x)."""
    if x <= 0:
        return 1.0
    if x < a + 1.0:
        return 1.0 - gammainc_lower_series(a, x)
    return gammainc_upper_contfrac(a, x)


# ---------------------------------------------------------------------------
# Distributions
# ---------------------------------------------------------------------------

def t_sf_two(t, df):
    """Two-sided tail probability P(|T| > |t|) for Student-t with df."""
    if df <= 0:
        return float("nan")
    x = df / (df + t * t)
    return betainc(df / 2.0, 0.5, x)


def t_cdf(t, df):
    p2 = t_sf_two(t, df)
    # one-sided CDF
    if t >= 0:
        return 1.0 - p2 / 2.0
    return p2 / 2.0


def t_ppf(p, df):
    """Inverse Student-t CDF via bisection (used for critical values / CI)."""
    if p <= 0 or p >= 1:
        raise ValueError("p must be in (0,1)")
    lo, hi = -1e3, 1e3
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def f_sf(f, d1, d2):
    """Upper tail P(F > f) for the F distribution."""
    if f <= 0:
        return 1.0
    x = d1 * f / (d1 * f + d2)
    return 1.0 - betainc(d1 / 2.0, d2 / 2.0, x)


def chi2_sf(x, k):
    """Upper tail P(X > x) for chi-square with k degrees of freedom."""
    return gammainc_upper(k / 2.0, x / 2.0)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def dagostino_k2(xs):
    """D'Agostino-Pearson K^2 normality test. Returns (K2, p_value)."""
    xs = list(xs)
    n = len(xs)
    if n < 8:
        return (float("nan"), float("nan"))
    g1 = skew_g1(xs)
    g2 = kurt_g2(xs)
    # skewness -> Z1
    y = g1 * math.sqrt((n + 1) * (n + 3) / (6.0 * (n - 2)))
    beta2 = (3.0 * (n * n + 27 * n - 70) * (n + 1) * (n + 3)) / \
            ((n - 2) * (n + 5) * (n + 7) * (n + 9))
    w2 = -1.0 + math.sqrt(2.0 * (beta2 - 1.0))
    w2 = max(w2, 1e-9)
    delta = 1.0 / math.sqrt(math.log(math.sqrt(w2)))
    alpha = math.sqrt(2.0 / (w2 - 1.0))
    z1 = delta * math.asinh(y / alpha)
    # kurtosis -> Z2 (Anscombe-Glynn)
    b2 = g2 + 3.0
    e = 3.0 * (n - 1) / (n + 1)
    varb2 = 24.0 * n * (n - 2) * (n - 3) / ((n + 1) ** 2 * (n + 3) * (n + 5))
    x = (b2 - e) / math.sqrt(varb2)
    sqrt_beta1 = 6.0 * (n * n - 5 * n + 2) / ((n + 7) * (n + 9)) * \
        math.sqrt(6.0 * (n + 3) * (n + 5) / (n * (n - 2) * (n - 3)))
    a = 6.0 + (8.0 / sqrt_beta1) * ((2.0 / sqrt_beta1) + math.sqrt(1.0 + 4.0 / (sqrt_beta1 ** 2)))
    z2 = ((1.0 - 2.0 / (9.0 * a)) - ((1.0 - 2.0 / a) / (1.0 + x * math.sqrt(2.0 / (a - 4.0)))) ** (1.0 / 3.0)) \
        / math.sqrt(2.0 / (9.0 * a))
    k2 = z1 * z1 + z2 * z2
    p = math.exp(-k2 / 2.0)  # chi2 with 2 df survival = exp(-k2/2)
    return (k2, p)


def anova_oneway(groups):
    """One-way ANOVA. groups: dict name -> list[float]. Returns (F, p, df1, df2)."""
    labels = [g for g in groups if len(groups[g]) > 0]
    k = len(labels)
    N = sum(len(groups[g]) for g in labels)
    if k < 2 or N <= k:
        return (float("nan"), float("nan"), k - 1, max(N - k, 0))
    grand = mean([v for g in labels for v in groups[g]])
    ss_between = sum(len(groups[g]) * (mean(groups[g]) - grand) ** 2 for g in labels)
    ss_within = sum(sum((v - mean(groups[g])) ** 2 for v in groups[g]) for g in labels)
    df1 = k - 1
    df2 = N - k
    if ss_within == 0:
        return (float("inf"), 0.0, df1, df2)
    f = (ss_between / df1) / (ss_within / df2)
    return (f, f_sf(f, df1, df2), df1, df2)


def _rankdata(vals):
    """Average ranks (1-based) handling ties."""
    order = sorted(range(len(vals)), key=lambda i: vals[i])
    ranks = [0.0] * len(vals)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def kruskal_wallis(groups):
    """Kruskal-Wallis H with tie correction. Returns (H, p, df)."""
    labels = [g for g in groups if len(groups[g]) > 0]
    k = len(labels)
    allv = [v for g in labels for v in groups[g]]
    N = len(allv)
    if k < 2 or N <= k:
        return (float("nan"), float("nan"), k - 1)
    ranks = _rankdata(allv)
    # sum of ranks per group
    pos = 0
    sum_r2_n = 0.0
    for g in labels:
        ng = len(groups[g])
        rs = sum(ranks[pos:pos + ng])
        sum_r2_n += rs * rs / ng
        pos += ng
    H = (12.0 / (N * (N + 1))) * sum_r2_n - 3.0 * (N + 1)
    # tie correction
    counts = {}
    for v in allv:
        counts[v] = counts.get(v, 0) + 1
    tie_term = sum(c ** 3 - c for c in counts.values() if c > 1)
    if tie_term:
        H /= (1.0 - tie_term / float(N ** 3 - N))
    df = k - 1
    return (H, chi2_sf(H, df), df)


def pearson_r(xs, ys):
    n = len(xs)
    if n < 3:
        return float("nan")
    mx, my = mean(xs), mean(ys)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sxx = sum((x - mx) ** 2 for x in xs)
    syy = sum((y - my) ** 2 for y in ys)
    if sxx == 0 or syy == 0:
        return float("nan")
    return sxy / math.sqrt(sxx * syy)


def pearson_p(r, n):
    """Two-sided p-value for a Pearson correlation under H0: rho=0."""
    if n < 3 or math.isnan(r) or abs(r) >= 1:
        return 0.0 if abs(r) >= 1 else float("nan")
    t = r * math.sqrt((n - 2) / (1 - r * r))
    return t_sf_two(t, n - 2)


def spearman_rho(xs, ys):
    if len(xs) < 3:
        return float("nan")
    rx = _rankdata(list(xs))
    ry = _rankdata(list(ys))
    return pearson_r(rx, ry)


def describe(xs):
    """Full descriptive block for one numeric column (missing values excluded)."""
    xs = [x for x in xs if x is not None]
    n = len(xs)
    if n == 0:
        return {"n": 0}
    lo, hi = mean_ci95(xs)
    q1 = quantile(xs, 0.25)
    q3 = quantile(xs, 0.75)
    return {
        "n": n,
        "mean": mean(xs),
        "sd": sd_sample(xs),
        "median": quantile(xs, 0.5),
        "q1": q1,
        "q3": q3,
        "iqr": q3 - q1,
        "min": min(xs),
        "max": max(xs),
        "skew_g1": skew_g1(xs),
        "kurt_g2": kurt_g2(xs),
        "mean_ci95": [lo, hi],
    }
