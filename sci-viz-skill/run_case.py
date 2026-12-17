#!/usr/bin/env python3
"""sci-viz-skill entry point.

Reads a case.json (with a platform-issued output_contract), builds publishable
research figures (distribution, grouped comparison, correlation, normality Q-Q),
computes the supporting statistics, writes real SVG + PNG previews, and emits a
contract-complete result.json with sources, evidence, uncertainty and provenance.

    python run_case.py --case /input/case.json --out /app/output

Exit codes: 0 = complete; 1 = partial (a real limitation was hit but files were
produced); 2 = fatal (input missing / unreadable). Outputs always land in --out.
"""
import argparse
import csv
import hashlib
import json
import math
import os
import platform
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "scripts"))

import statistics as st          # local pure-python stats (scripts/statistics.py)
import charts                    # figure builders
from viz import Canvas, Plot, grayscale_report

SKILL_VERSION = "1.1.0"

# Canonical profiles for well-known UCI datasets when the CSV has no header row.
# Matched by column count + filename hint; otherwise generic names are used.
KNOWN = {
    "iris": {"n": 5, "numeric": 4,
             "names": ["sepal_length", "sepal_width", "petal_length", "petal_width", "species"],
             "group": "species"},
    "wine": {"n": 14, "numeric": 13, "names": None, "group": "class"},
    "concrete": {"n": 9, "numeric": 9, "names": None, "group": None},
}


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_float(s):
    try:
        return float(str(s).strip())
    except (TypeError, ValueError):
        return None


def _read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        sample = fh.read(4096)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
            delim = dialect.delimiter
        except Exception:  # noqa: BLE001
            delim = "\t" if path.lower().endswith(".tsv") else ","
        fh.seek(0)
        rows = [r for r in csv.reader(fh, delimiter=delim) if any(str(c).strip() for c in r)]
    return rows


def _read_json_table(path):
    obj = json.load(open(path, encoding="utf-8-sig"))
    if isinstance(obj, dict):
        # find first list-of-dicts value, else treat dict as one row
        for v in obj.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                obj = v
                break
        else:
            obj = [obj]
    if not isinstance(obj, list) or not obj or not isinstance(obj[0], dict):
        raise ValueError("unsupported JSON table shape")
    header = list(obj[0].keys())
    body = [[("" if r.get(h) is None else str(r.get(h))) for h in header] for r in obj]
    return header, body, True


def _read_sqlite(path):
    import sqlite3
    con = sqlite3.connect(path)
    try:
        cur = con.cursor()
        names = [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        if not names:
            raise ValueError("no user tables in database")
        best = None
        for nm in names:
            try:
                cur.execute('SELECT * FROM "%s" LIMIT 5' % nm.replace('"', '""'))
                cols = [d[0] for d in cur.description]
                cur.execute('SELECT * FROM "%s"' % nm.replace('"', '""'))
                rows = cur.fetchall()
                numeric = sum(1 for v in rows[0] if _parse_float(v) is not None) if rows else 0
                score = (len(rows), numeric)
                if best is None or score > best[0]:
                    best = (score, nm, cols, rows)
            except Exception:  # noqa: BLE001
                continue
        if best is None:
            raise ValueError("no readable table")
        _score, nm, cols, rows = best
        body = [["" if v is None else str(v) for v in r] for r in rows]
        return [str(c) for c in cols], body, True, nm
    finally:
        con.close()


def _profile_for(data_name, ncols):
    lower = os.path.basename(data_name).lower()
    for key, prof in KNOWN.items():
        if key in lower and prof["n"] == ncols:
            return prof
    for key, prof in KNOWN.items():  # fallback: match by column count only
        if prof["n"] == ncols and key in lower:
            return prof
    return None


def load_table(case):
    data_name = case.get("data") or case.get("dataset") or case.get("table")
    if not data_name:
        raise ValueError("case.json has no 'data' field")
    base = os.path.dirname(os.path.abspath(case["__case_path__"]))
    path = data_name if os.path.isabs(data_name) else os.path.join(base, data_name)
    if not os.path.exists(path):
        alt = os.path.join(base, os.path.basename(data_name))
        path = alt if os.path.exists(alt) else path
    if not os.path.exists(path):
        raise FileNotFoundError("data file not found: %s" % data_name)

    ext = os.path.splitext(path)[1].lower()
    db_table = None
    if ext in (".db", ".sqlite", ".sqlite3"):
        header, body, has_header, db_table = _read_sqlite(path)
        return {"path": path, "name": os.path.basename(path), "header": header,
                "rows": body, "has_header": has_header, "n_rows": len(body), "db_table": db_table}
    if ext == ".json":
        header, body, has_header = _read_json_table(path)
        return {"path": path, "name": os.path.basename(path), "header": header,
                "rows": body, "has_header": has_header, "n_rows": len(body)}

    rows = _read_rows(path)
    if not rows:
        raise ValueError("empty data file")
    numeric_in_row0 = sum(1 for c in rows[0] if _parse_float(c) is not None)
    has_header = numeric_in_row0 == 0
    if has_header:
        header = [str(c).strip() for c in rows[0]]
        body = rows[1:]
    else:
        ncols = len(rows[0])
        prof = _profile_for(data_name, ncols)
        if prof and prof.get("names") and len(prof["names"]) == ncols:
            header = list(prof["names"])
        else:
            header = ["col%d" % (i + 1) for i in range(ncols)]
        body = rows
    n = len(header)
    body = [r + [""] * (n - len(r)) if len(r) < n else r[:n] for r in body]
    return {"path": path, "name": os.path.basename(path), "header": header,
            "rows": body, "has_header": has_header, "n_rows": len(body)}


def classify(table):
    cols = table["header"]
    numeric, categorical = [], []
    for j, name in enumerate(cols):
        vals = [r[j] for r in table["rows"]]
        parsed = [_parse_float(v) for v in vals]
        n_ok = sum(1 for p in parsed if p is not None)
        n_nonblank = sum(1 for v in vals if str(v).strip() != "")
        if n_nonblank and n_ok / n_nonblank >= 0.9 and n_ok >= 3:
            numeric.append(name)
        else:
            categorical.append(name)
    return numeric, categorical


def build_series(table, col, group_col=None):
    idx = {name: i for i, name in enumerate(table["header"])}
    if col not in idx:
        return {}
    ci = idx[col]
    if group_col and group_col in idx:
        gi = idx[group_col]
        out = {}
        for r in table["rows"]:
            v = _parse_float(r[ci])
            if v is None:
                continue
            g = str(r[gi]).strip() or "NA"
            out.setdefault(g, []).append(v)
        return out
    vals = [_parse_float(r[ci]) for r in table["rows"]]
    return {"all": [v for v in vals if v is not None]}


def main():
    ap = argparse.ArgumentParser(description="sci-viz-skill: research data -> publishable figures")
    ap.add_argument("--case", required=True, help="path to case.json")
    ap.add_argument("--out", required=True, help="output directory")
    args = ap.parse_args()

    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    fig_dir = os.path.join(out, "figures")
    os.makedirs(fig_dir, exist_ok=True)

    # ---- load case + contract (contract is authoritative, read from input) ----
    try:
        with open(args.case, encoding="utf-8-sig") as fh:
            case = json.load(fh)
    except Exception as exc:  # noqa: BLE001
        print("[FATAL] cannot read case.json: %s" % exc, file=sys.stderr)
        return 2
    case["__case_path__"] = os.path.abspath(args.case)
    contract = case.get("output_contract") or {}
    required_fields = contract.get("required_fields") if isinstance(contract, dict) else contract
    if not isinstance(required_fields, list):
        required_fields = []

    uncertainty = []
    change_log = []
    try:
        table = load_table(case)
    except Exception as exc:  # noqa: BLE001
        print("[FATAL] data load failed: %s" % exc, file=sys.stderr)
        # still emit a minimal honest result so the run is not "no result"
        res = {"case_id": case.get("case_id", ""), "status": "error",
               "uncertainty": ["data load failed: %s" % exc],
               "sources": [], "provenance": {"skill": "sci-viz-skill"}}
        for f in required_fields:
            res.setdefault(f, None)
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=2)
        return 2

    numeric, categorical = classify(table)
    group_col = case.get("group")
    if group_col not in table["header"]:
        # resolve: if no header and a canonical group name exists, map to first categorical
        prof = _profile_for(os.path.basename(table["name"]), len(table["header"]))
        if prof and prof.get("group") and prof["group"] in table["header"]:
            group_col = prof["group"]
        elif group_col in categorical:
            pass
        elif categorical:
            group_col = categorical[0]
        else:
            group_col = None
    if group_col is None:
        uncertainty.append("No categorical grouping column found; grouped comparison and effects omitted (descriptive + correlation only).")

    # missing-value accounting (we never impute)
    missing = {}
    for name in table["header"]:
        j = table["header"].index(name)
        cnt = sum(1 for r in table["rows"] if str(r[j]).strip() == "")
        if cnt:
            missing[name] = cnt
    if missing:
        change_log.append("Missing cells detected and excluded per analysis (no imputation): %s" % missing)

    # ---- statistics ----
    desc = {}
    for col in numeric:
        vals = [_parse_float(r[table["header"].index(col)]) for r in table["rows"]]
        vals = [v for v in vals if v is not None]
        d = st.describe(vals)
        # normality via D'Agostino K^2
        k2, pval = st.dagostino_k2(vals)
        d["normality"] = {"test": "D'Agostino-Pearson K2", "K2": _r(k2, 4), "p_value": _r(pval, 4),
                          "normal_at_0.05": (pval is not None and pval == pval and pval > 0.05)}
        desc[col] = _clean(d)

    group_tests = []
    if group_col and len(numeric) >= 1:
        for col in numeric[:1] + numeric[1:]:
            series = build_series(table, col, group_col)
            levels = {k: v for k, v in series.items() if len(v) >= 2}
            if len(levels) < 2:
                continue
            f, fp, df1, df2 = st.anova_oneway(levels)
            h, hp, hdf = st.kruskal_wallis(levels)
            normal_all = all(
                (lambda kp: kp[1] is not None and kp[1] == kp[1] and kp[1] > 0.05)(st.dagostino_k2(v))
                for v in levels.values() if len(v) >= 8)
            chosen = "one-way ANOVA (F)" if normal_all else "Kruskal-Wallis (H)"
            group_tests.append({
                "variable": col, "group": group_col,
                "levels": {k: len(v) for k, v in levels.items()},
                "anova": {"F": _r(f, 4), "p_value": _r(fp, 4), "df1": df1, "df2": df2},
                "kruskal": {"H": _r(h, 4), "p_value": _r(hp, 4), "df": hdf},
                "chosen": chosen,
                "reason": ("all groups pass D'Agostino normality -> parametric ANOVA"
                           if normal_all else
                           "at least one group fails normality -> rank-based Kruskal-Wallis"),
            })

    correlations = []
    if len(numeric) >= 2:
        x_idx = table["header"].index(numeric[0])
        for col in numeric[1:]:
            y_idx = table["header"].index(col)
            xs, ys = [], []
            for r in table["rows"]:
                xv, yv = _parse_float(r[x_idx]), _parse_float(r[y_idx])
                if xv is not None and yv is not None:
                    xs.append(xv); ys.append(yv)
            if len(xs) >= 3:
                r = st.pearson_r(xs, ys)
                correlations.append({"x": numeric[0], "y": col, "n": len(xs),
                                     "pearson_r": _r(r, 4), "p_value": _r(st.pearson_p(r, len(xs)), 4),
                                     "spearman_rho": _r(st.spearman_rho(xs, ys), 4)})

    # ---- figures (real SVG + PNG) ----
    figures = []
    viz_meta = {"palette": "Okabe-Ito (colour-blind safe)", "markers": "distinct per series",
                "axis_units": "see each figure", "note": "vector SVG + 2x supersampled PNG"}
    charts_made = []

    def _save(fig_name, canvas, caption, kind, encoding, reason):
        svg_path = os.path.join(fig_dir, fig_name + ".svg")
        with open(svg_path, "w", encoding="utf-8") as fh:
            fh.write(canvas.to_svg())
        png_path = os.path.join(fig_dir, fig_name + ".png")
        png_ok = canvas.save_png(png_path)
        figures.append({
            "name": fig_name, "kind": kind,
            "svg": os.path.relpath(svg_path, out).replace("\\", "/"),
            "png": (os.path.relpath(png_path, out).replace("\\", "/") if png_ok else None),
            "caption": caption, "encoding": encoding, "selection_reason": reason,
            "svg_sha256": _sha(svg_path),
        })
        charts_made.append({"kind": kind, "file": fig_name + ".svg", "reason": reason})

    primary = numeric[0] if numeric else None
    # 1) distribution histogram
    if primary:
        series = build_series(table, primary, group_col) if group_col else build_series(table, primary)
        if series:
            fig = charts.histogram(series, title="Distribution of %s" % primary,
                                   xlabel="%s" % primary, ylabel="Count")
            cap = ("Overlaid histograms of %s across %d groups. Bars are counts per bin; "
                   "colour is redundant with the series legend." % (primary, len(series)))
            _save("fig1_distribution", fig, cap, "histogram",
                  {"x": "position (bin)", "y": "length (count)", "colour": "group"},
                  "Continuous measurement on a distributional question -> histogram (not a pie chart, which cannot show spread).")
    # 2) grouped comparison boxplot
    if primary and group_col and len(build_series(table, primary, group_col)) >= 2:
        series = build_series(table, primary, group_col)
        fig = charts.boxplot(series, title="%s by %s" % (primary, group_col), ylabel=primary)
        gt = next((t for t in group_tests if t["variable"] == primary), None)
        test_txt = "" if not gt else (" %s: p = %s." % (gt["chosen"], gt["anova"]["p_value"] if "ANOVA" in gt["chosen"] else gt["kruskal"]["p_value"]))
        cap = ("Box plots (median line, IQR box, 1.5xIQR whiskers) of %s by %s; jittered points show raw values.%s"
               % (primary, group_col, test_txt))
        _save("fig2_grouped_comparison", fig, cap, "boxplot",
              {"y": "%s (cm/unit)" % primary, "x": group_col, "colour": group_col},
              "Comparing a continuous variable across categories -> box plot (shows spread and outliers; a bar of means would hide them).")
    # 3) correlation scatter
    if len(numeric) >= 2:
        xs, ys, groups = [], [], []
        xi, yi = table["header"].index(numeric[0]), table["header"].index(numeric[1])
        for r in table["rows"]:
            xv, yv = _parse_float(r[xi]), _parse_float(r[yi])
            if xv is not None and yv is not None:
                xs.append(xv); ys.append(yv)
                groups.append(str(r[table["header"].index(group_col)]).strip() if group_col else "all")
        if len(xs) >= 3:
            # least squares fit
            mx, my = st.mean(xs), st.mean(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
            slope = sxy / sxx if sxx else 0.0
            intercept = my - slope * mx
            r = st.pearson_r(xs, ys)
            fig = charts.scatter(xs, ys, groups, title="%s vs %s" % (numeric[1], numeric[0]),
                                 xlabel=numeric[0], ylabel=numeric[1],
                                 fit=(slope, intercept), r=r, rp=st.pearson_p(r, len(xs)))
            cap = ("Scatter of %s (x) vs %s (y) with least-squares line; r = %s over n = %d. "
                   "Axis units follow source columns." % (numeric[0], numeric[1], _r(r, 3), len(xs)))
            _save("fig3_correlation", fig, cap, "scatter",
                  {"x": numeric[0], "y": numeric[1], "colour": group_col or "single", "line": "OLS fit"},
                  "Two continuous variables, correlation question -> scatter with fit (a line chart implies ordered time, which is not the case).")
    # 4) Q-Q normality diagnostic
    if primary:
        vals = [v for v in (_parse_float(r[table["header"].index(primary)]) for r in table["rows"]) if v is not None]
        if len(vals) >= 8:
            fig = charts.qq(vals, title="Normal Q-Q: %s" % primary)
            cap = ("Normal Q-Q plot for %s (n = %d). Points near the reference line support normality; "
                   "systematic curvature indicates skew/tails and justifies a rank-based test." % (primary, len(vals)))
            _save("fig4_qq_normality", fig, cap, "qq",
                  {"x": "theoretical normal quantile", "y": "sample quantile", "line": "expected under normality"},
                  "Distributional assumption check -> Q-Q plot to support the ANOVA-vs-Kruskal decision.")

    # grayscale / CVD check
    n_series = max((len(build_series(table, primary, group_col)) if (primary and group_col) else 1), 1)
    # 5) grouped means with 95% CI error bars + significance bracket
    if primary and group_col and len(build_series(table, primary, group_col)) >= 2:
        series = build_series(table, primary, group_col)
        gt = next((t for t in group_tests if t["variable"] == primary), None)
        p_txt = None
        if gt:
            pv = gt["anova"]["p_value"] if "ANOVA" in gt["chosen"] else gt["kruskal"]["p_value"]
            if pv is not None:
                p_txt = ("p < 0.001" if pv < 0.001 else "p = %.3g" % pv)
        fig = charts.bar_ci(series, title="Mean %s by %s (95%% CI)" % (primary, group_col),
                            ylabel=primary, p_text=p_txt)
        cap = ("Grouped means of %s by %s with 95%% confidence-interval error bars; "
               "the bracket shows the omnibus test result (%s)."
               % (primary, group_col, gt["chosen"] if gt else "n/a"))
        _save("fig5_grouped_means_ci", fig, cap, "bar_ci",
              {"y": "%s mean" % primary, "x": group_col, "error_bar": "95% CI", "bracket": "omnibus p"},
              "Mean comparison with uncertainty -> bar + 95% CI error bars (a bare bar hides uncertainty); bracket states the omnibus test.")

    gray_ok, gray_detail = grayscale_report(n_series)
    viz_meta["grayscale_check"] = {"ok": gray_ok, "detail": gray_detail}

    # data-quality report (five cleaning dimensions, per record, never imputing)
    data_quality = _data_quality(table, numeric, categorical)

    # ---- assemble result.json ----
    sources = [{"path": table["name"], "sha256": _sha(table["path"]), "rows": table["n_rows"],
                "columns": len(table["header"]), "has_header": table["has_header"]}]
    evidence = {"figures_svg": [f["svg"] for f in figures],
                "figures_png": [f["png"] for f in figures if f["png"]],
                "data_sha256": sources[0]["sha256"]}
    status = "ok"
    if uncertainty or not figures:
        status = "partial"
    if not figures:
        uncertainty.append("No figures produced: numeric columns insufficient for the requested chart types.")

    result = {
        "case_id": case.get("case_id", ""),
        "status": status,
        "task": case.get("task", ""),
        # injected-contract-facing section
        "figures": [{"name": f["name"], "kind": f["kind"], "file": f["svg"], "svg": f["svg"],
                     "png": f["png"], "caption": f["caption"],
                     "encoding": f["encoding"], "selection_reason": f["selection_reason"]}
                    for f in figures],
        "visualization": {
            "groups": group_col,
            "numeric_columns": numeric,
            "categorical_columns": categorical,
            "palette": viz_meta["palette"],
            "grayscale_check": viz_meta["grayscale_check"],
            "chart_selection": charts_made,
            "panel_labels": ["(A) " + f["name"] for f in figures],
        },
        "statistics": {
            "descriptive": desc,
            "group_tests": group_tests,
            "correlations": correlations,
        },
        "data_quality": data_quality,
        "sources": sources,
        "evidence": evidence,
        "change_log": change_log or ["No cell values modified; only derived statistics and figures were produced."],
        "uncertainty": uncertainty or [
            "Values are read as-is; missing cells are excluded per analysis and never imputed.",
            "Tests assume independent observations; the source does not document sampling design.",
        ],
        "provenance": {
            "skill": "sci-viz-skill", "version": SKILL_VERSION,
            "python": platform.python_version(),
            "dependencies": "stdlib + Pillow (PNG); SVG needs no third-party lib",
            "replay": "python run_case.py --case %s --out <new_dir>" % os.path.basename(args.case),
            "figures": len(figures),
        },
        "rendering": {
            "backend": "pillow" if any(f["png"] for f in figures) else "svg-only",
            "ok": bool(figures),
            "status": "ok" if figures else "not_attempted",
            "previews": [f["png"] for f in figures if f["png"]],
            "notes": "SVG (vector) + PNG (2x supersampled) written under figures/",
        },
    }

    # ensure every injected contract field exists (honest null if truly absent)
    present, missing_fields = [], []
    for f in required_fields:
        if f in result and result[f] not in (None, "", [], {}):
            present.append(f)
        else:
            result.setdefault(f, None)
            missing_fields.append(f)
    result["contract_coverage"] = {
        "required_fields": required_fields,
        "present_fields": present,
        "missing_fields": missing_fields,
        "all_present": not missing_fields,
    }

    with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    print("[OK] %s: %d figures, %d numeric columns, status=%s"
          % (result["case_id"], len(figures), len(numeric), status))
    if missing_fields:
        print("[WARN] contract fields not derivable: %s" % missing_fields)
        return 1
    return 0


def _r(x, nd):
    try:
        if isinstance(x, float) and (x != x or math.isinf(x)):
            return None
        return round(float(x), nd)
    except Exception:  # noqa: BLE001
        return None


def _data_quality(table, numeric, categorical):
    """Field-level data-quality report: missing, duplicates, type issues, ranges.

    Reports counts and affected records; never imputes or silently drops.
    """
    header = table["header"]
    rows = table["rows"]
    n = len(rows)
    fields = []
    total_missing = 0
    dup_rows = 0
    seen = set()
    for r in rows:
        key = tuple(str(c).strip() for c in r)
        if key in seen:
            dup_rows += 1
        else:
            seen.add(key)
    for j, name in enumerate(header):
        vals = [r[j] for r in rows]
        blank = sum(1 for v in vals if str(v).strip() == "")
        parsed = [_parse_float(v) for v in vals]
        nonblank = [v for v in vals if str(v).strip() != ""]
        nonnum = sum(1 for v in nonblank if _parse_float(v) is None)
        total_missing += blank
        entry = {"field": name,
                 "kind": "numeric" if name in numeric else "categorical",
                 "n": n,
                 "missing": blank,
                 "missing_rate": round(blank / n, 6) if n else None}
        if name in numeric:
            nums = [p for p in parsed if p is not None]
            if nums:
                q1 = st.quantile(nums, 0.25)
                q3 = st.quantile(nums, 0.75)
                iqr = q3 - q1
                lo_f, hi_f = q1 - 1.5 * iqr, q3 + 1.5 * iqr
                outliers = sum(1 for v in nums if v < lo_f or v > hi_f)
                entry.update({"min": round(min(nums), 6), "max": round(max(nums), 6),
                              "iqr_outliers": outliers,
                              "non_numeric": nonnum})
        else:
            entry["levels"] = len(set(str(v).strip() for v in vals if str(v).strip() != ""))
            entry["non_numeric"] = 0
        entry["action"] = "exclude missing rows from that field's analysis (no imputation)" if blank else "none"
        fields.append(entry)
    return {
        "n_rows": n,
        "n_fields": len(header),
        "total_missing_cells": total_missing,
        "duplicate_rows": dup_rows,
        "fields": fields,
        "policy": "missing values are excluded per analysis and marked, never imputed; duplicates reported, not silently dropped",
    }


def _clean(d):
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            out[k] = _clean(v)
        elif isinstance(v, list):
            out[k] = [round(float(x), 4) if isinstance(x, (int, float)) else x for x in v]
        elif isinstance(v, float):
            out[k] = _r(v, 4)
        else:
            out[k] = v
    return out


if __name__ == "__main__":
    sys.exit(main())

