"""Figure builders. Each returns a finished Canvas (SVG + PNG) for one figure type."""
from viz import Canvas, Plot, PALETTE, MARKERS, nice_ticks
import statistics as st


def _fmt(v, nd=3):
    try:
        return ("%." + str(nd) + "f") % v
    except Exception:  # noqa: BLE001
        return str(v)


def histogram(series, bins=12, title="Distribution of sepal length by species",
              xlabel="Sepal length (cm)", ylabel="Count"):
    """Overlaid step histograms, one per group, shared bin edges."""
    allv = [v for vs in series.values() for v in vs]
    lo, hi = min(allv), max(allv)
    if hi == lo:
        hi = lo + 1
    width = (hi - lo) / bins
    edges = [lo + i * width for i in range(bins + 1)]
    counts = {}
    ymax = 1
    for name, vs in series.items():
        cnt = [0] * bins
        for v in vs:
            idx = min(int((v - lo) / width), bins - 1) if width else 0
            cnt[idx] += 1
        counts[name] = cnt
        ymax = max(ymax, max(cnt))
    W, H = 720, 460
    c = Canvas(W, H)
    p = Plot(c, 78, 56, W - 150, H - 74)
    xt = nice_ticks(lo, hi, 6)
    yt = nice_ticks(0, ymax, 5)
    top = yt[-1] if yt else ymax
    p.axes(lo, hi, 0, max(top, ymax), xt, yt, xlabel, ylabel, title=title)
    for gi, (name, cnt) in enumerate(counts.items()):
        color = PALETTE[gi % len(PALETTE)]
        pts = []
        for i in range(bins):
            x_l = p.sx(edges[i], lo, hi)
            x_r = p.sx(edges[i + 1], lo, hi)
            yy = p.sy(cnt[i], 0, max(top, ymax))
            pts.append((x_l, yy))
            pts.append((x_r, yy))
        c.polyline(pts, color, 2)
    # legend
    _legend(c, list(counts.keys()), W - 140, 70)
    return c


def boxplot(series, title="Distribution of sepal length by species",
            ylabel="Sepal length (cm)"):
    """Grouped box plot with whiskers (1.5 IQR), median line and jittered points."""
    names = list(series.keys())
    allv = [v for vs in series.values() for v in vs]
    lo, hi = min(allv), max(allv)
    pad = (hi - lo) * 0.1 if hi > lo else 1
    ylo, yhi = lo - pad, hi + pad
    W, H = 720, 460
    c = Canvas(W, H)
    p = Plot(c, 78, 56, W - 40, H - 74)
    yt = nice_ticks(ylo, yhi, 6)
    p.axes(0, len(names), ylo, yhi, [], yt, "", ylabel, title=title)
    slot = (p.x1 - p.x0) / len(names)
    for gi, name in enumerate(names):
        vs = sorted(series[name])
        q1 = st.quantile(vs, 0.25)
        q2 = st.quantile(vs, 0.5)
        q3 = st.quantile(vs, 0.75)
        iqr = q3 - q1
        lofence, hifence = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        inside = [v for v in vs if lofence <= v <= hifence]
        wlo, whi = min(inside), max(inside)
        cx = p.x0 + slot * (gi + 0.5)
        bw = slot * 0.42
        color = PALETTE[gi % len(PALETTE)]
        # whisker line
        c.line(cx, p.sy(wlo, ylo, yhi), cx, p.sy(whi, ylo, yhi), "#333333", 1)
        c.line(cx - bw * 0.3, p.sy(wlo, ylo, yhi), cx + bw * 0.3, p.sy(wlo, ylo, yhi), "#333333", 1)
        c.line(cx - bw * 0.3, p.sy(whi, ylo, yhi), cx + bw * 0.3, p.sy(whi, ylo, yhi), "#333333", 1)
        # box
        c.rect(cx - bw / 2, p.sy(q3, ylo, yhi), bw, p.sy(q1, ylo, yhi) - p.sy(q3, ylo, yhi),
               fill="#FFFFFF", outline=color, width=2)
        c.line(cx - bw / 2, p.sy(q2, ylo, yhi), cx + bw / 2, p.sy(q2, ylo, yhi), color, 2)
        # jittered points (deterministic offset by index, no randomness)
        for j, v in enumerate(vs):
            off = ((j % 7) - 3) / 3.0 * (bw * 0.28)
            c.marker(cx + off, p.sy(v, ylo, yhi), 2.6, color, MARKERS[gi % len(MARKERS)])
        c.text(cx, p.y1 + 18, name, 11, "#222222", "middle")
    return c


def scatter(xs, ys, groups, title, xlabel, ylabel, fit=None, r=None, rp=None):
    """Scatter with optional least-squares fit line and correlation annotation."""
    lo_x, hi_x = min(xs), max(xs)
    lo_y, hi_y = min(ys), max(ys)
    px = (hi_x - lo_x) * 0.08 if hi_x > lo_x else 1
    py = (hi_y - lo_y) * 0.08 if hi_y > lo_y else 1
    xlo, xhi = lo_x - px, hi_x + px
    ylo, yhi = lo_y - py, hi_y + py
    W, H = 720, 460
    c = Canvas(W, H)
    p = Plot(c, 78, 56, W - 40, H - 74)
    xt = nice_ticks(xlo, xhi, 6)
    yt = nice_ticks(ylo, yhi, 6)
    p.axes(xlo, xhi, ylo, yhi, xt, yt, xlabel, ylabel, title=title)
    names = sorted(set(groups))
    for i, (x, y) in enumerate(zip(xs, ys)):
        gi = names.index(groups[i])
        color = PALETTE[gi % len(PALETTE)]
        c.marker(p.sx(x, xlo, xhi), p.sy(y, ylo, yhi), 3.2, color, MARKERS[gi % len(MARKERS)])
    if fit is not None:
        slope, intercept = fit
        x1, x2 = lo_x, hi_x
        c.line(p.sx(x1, xlo, xhi), p.sy(slope * x1 + intercept, ylo, yhi),
               p.sx(x2, xlo, xhi), p.sy(slope * x2 + intercept, ylo, yhi), "#444444", 2, dash="6,4")
    if r is not None:
        ann = "r = %s, p = %s" % (_fmt(r, 3), _fmt(rp, 4) if rp is not None else "n/a")
        c.text(p.x0 + 10, p.y0 + 18, ann, 12, "#222222")
    _legend(c, names, W - 130, 70)
    return c


def qq(values, title, xlabel="Theoretical quantiles", ylabel="Sample quantiles"):
    """Normal Q-Q plot to support the normality decision visually."""
    vs = sorted(values)
    n = len(vs)
    m = st.mean(vs)
    s = st.sd_sample(vs)
    # theoretical quantiles via inverse normal (Acklam approximation)
    theo = [_norm_ppf((i + 0.5) / n) for i in range(n)]
    lo, hi = min(theo), max(theo)
    ylo, yhi = min(vs), max(vs)
    pxp = (hi - lo) * 0.08
    pyp = (yhi - ylo) * 0.08
    W, H = 720, 460
    c = Canvas(W, H)
    p = Plot(c, 78, 56, W - 40, H - 74)
    xt = nice_ticks(lo - pxp, hi + pxp, 6)
    yt = nice_ticks(ylo - pyp, yhi + pyp, 6)
    p.axes(lo - pxp, hi + pxp, ylo - pyp, yhi + pyp, xt, yt, xlabel, ylabel, title=title)
    for t, v in zip(theo, vs):
        c.marker(p.sx(t, lo - pxp, hi + pxp), p.sy(v, ylo - pyp, yhi + pyp), 2.8, PALETTE[4], "circle")
    # reference line sample = m + s*t
    c.line(p.sx(lo, lo - pxp, hi + pxp), p.sy(m + s * lo, ylo - pyp, yhi + pyp),
           p.sx(hi, lo - pxp, hi + pxp), p.sy(m + s * hi, ylo - pyp, yhi + pyp), "#D55E00", 2, dash="6,4")
    return c


def bar_ci(series, title, ylabel, p_text=None):
    """Grouped means with 95% CI error bars and an optional significance bracket."""
    names = list(series.keys())
    data = [series[n] for n in names]
    means = [st.mean(d) for d in data]
    cis = [st.mean_ci95(d) for d in data]
    los = [c[0] for c in cis]
    his = [c[1] for c in cis]
    lo = min(los)
    hi = max(his)
    pad = (hi - lo) * 0.15 if hi > lo else 1.0
    ylo = min(0.0, lo - pad)
    yhi = hi + (hi - ylo) * 0.30  # headroom for the significance bracket + label
    W, H = 720, 460
    c = Canvas(W, H)
    p = Plot(c, 78, 56, W - 40, H - 74)
    yt = nice_ticks(ylo, yhi, 6)
    p.axes(0, len(names), ylo, yhi, [], yt, "", ylabel, title=title)
    slot = (p.x1 - p.x0) / len(names)
    base = p.sy(max(ylo, 0.0), ylo, yhi)
    for i, (n, m, l, h) in enumerate(zip(names, means, los, his)):
        cx = p.x0 + slot * (i + 0.5)
        bw = slot * 0.5
        color = PALETTE[i % len(PALETTE)]
        ytop = p.sy(m, ylo, yhi)
        c.rect(cx - bw / 2, min(base, ytop), bw, abs(base - ytop), fill=color, outline=color)
        c.line(cx, p.sy(l, ylo, yhi), cx, p.sy(h, ylo, yhi), "#333333", 2)
        c.line(cx - bw * 0.22, p.sy(l, ylo, yhi), cx + bw * 0.22, p.sy(l, ylo, yhi), "#333333", 2)
        c.line(cx - bw * 0.22, p.sy(h, ylo, yhi), cx + bw * 0.22, p.sy(h, ylo, yhi), "#333333", 2)
        c.marker(cx, ytop, 3.2, "#333333", "circle")
        c.text(cx, p.y1 + 18, n, 11, "#222222", "middle")
    if p_text:
        bx0 = p.x0 + slot * 0.5
        bx1 = p.x0 + slot * (len(names) - 0.5)
        yb = p.sy(hi + (hi - ylo) * 0.12, ylo, yhi)
        c.line(bx0, yb, bx1, yb, "#333333", 1)
        c.line(bx0, yb, bx0, yb + 5, "#333333", 1)
        c.line(bx1, yb, bx1, yb + 5, "#333333", 1)
        c.text((bx0 + bx1) / 2, yb - 4, p_text, 11, "#333333", "middle")
    return c


def _legend(c, names, x, y):
    for i, name in enumerate(names):
        yy = y + i * 20
        c.marker(x, yy, 4, PALETTE[i % len(PALETTE)], MARKERS[i % len(MARKERS)])
        c.text(x + 12, yy + 4, name, 12, "#222222")


# --- inverse normal CDF (Acklam) for Q-Q plots -----------------------------
def _norm_ppf(p):
    if p <= 0.0:
        return -8.0
    if p >= 1.0:
        return 8.0
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02,
         1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02,
         6.680131188771972e+01, -1.328068155288572e+01]
    cc = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00,
          -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00,
         3.754408661907416e+00]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math_sqrt(-2 * math_log(p))
        return (((((cc[0] * q + cc[1]) * q + cc[2]) * q + cc[3]) * q + cc[4]) * q + cc[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > phigh:
        q = math_sqrt(-2 * math_log(1 - p))
        return -(((((cc[0] * q + cc[1]) * q + cc[2]) * q + cc[3]) * q + cc[4]) * q + cc[5]) / \
               ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / \
           (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


import math as _math
math_sqrt = _math.sqrt
math_log = _math.log
