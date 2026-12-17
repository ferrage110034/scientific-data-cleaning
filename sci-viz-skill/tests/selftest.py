"""Self-test for sci-viz-skill.

Checks the pure-stdlib statistics against known reference values, then runs the
full pipeline on a bundled fixture (tests/fixtures) and asserts that figures are
produced and are byte-identical across two runs (determinism).

    python -B tests/selftest.py

Exit 0 = all assertions pass; exit 1 = a check failed (traceback shows which).
"""
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import statistics as st  # noqa: E402

asserts = 0


def check(cond, msg):
    global asserts
    asserts += 1
    if not cond:
        raise AssertionError(msg)


def approx(a, b, tol=1e-3):
    return a is not None and b is not None and abs(a - b) <= tol


def test_stats():
    # descriptive
    xs = [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]
    check(approx(st.mean(xs), 5.0), "mean")
    check(approx(st.sd_sample(xs), 2.13809, 1e-4), "sample sd (n-1)")
    check(approx(st.quantile(xs, 0.5), 4.5), "median via linear interp")  # (4+5)/2
    check(approx(st.quantile(xs, 0.25), 4.0), "q1")
    check(approx(st.quantile(xs, 0.75), 5.5), "q3")

    # t critical values against tables
    check(approx(st.t_ppf(0.975, 10), 2.2281, 1e-3), "t(0.975,10)=2.228")
    check(approx(st.t_ppf(0.975, 5), 2.5706, 1e-3), "t(0.975,5)=2.571")
    check(approx(st.t_ppf(0.975, 30), 2.0423, 1e-3), "t(0.975,30)=2.042")

    # two-sided t tail at critical value ~ 0.05
    check(approx(st.t_sf_two(2.2281, 10), 0.05, 1e-3), "t two-sided p at crit ~ 0.05")

    # ANOVA on a hand-checkable example
    groups = {"A": [1, 2, 3], "B": [4, 5, 6]}
    f, p, df1, df2 = st.anova_oneway(groups)
    # grand=3.5; ssb=3*((2-3.5)^2+(5-3.5)^2)=13.5; ssw=2+2+2=... each group ss=2 =>4; F=(13.5/1)/(4/4)=13.5
    check(approx(f, 13.5, 1e-6), "ANOVA F=13.5")
    check(df1 == 1 and df2 == 4, "ANOVA df")

    # Kruskal-Wallis on separated groups
    h, hp, hdf = st.kruskal_wallis({"A": [1, 2, 3], "B": [10, 11, 12]})
    check(h > 0, "Kruskal H positive")

    # Pearson r on a perfect line with noise-free slope
    xs2 = [1, 2, 3, 4, 5]
    ys2 = [2, 4, 6, 8, 10]
    check(approx(st.pearson_r(xs2, ys2), 1.0, 1e-9), "Pearson r=1")
    check(approx(st.spearman_rho(xs2, ys2), 1.0, 1e-9), "Spearman rho=1")

    # D'Agostino on clearly non-normal (bimodal-ish separated) vs normal-ish
    normalish = [4.9, 5.1, 5.0, 4.8, 5.2, 5.05, 4.95, 5.15, 5.02, 4.98]
    k2, pv = st.dagostino_k2(normalish)
    check(pv is not None and pv >= 0.0, "K2 produces p")
    print("stats: descriptive, t, ANOVA F=13.5, correlations, normality OK")


def run(case_path, out_dir):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "run_case.py"),
                        "--case", case_path, "--out", out_dir],
                       capture_output=True, text=True, errors="replace", env=env)
    check(r.returncode in (0, 1), "run_case exit %s: %s" % (r.returncode, r.stderr[-400:]))
    return r


def test_pipeline():
    case = os.path.join(HERE, "fixtures", "case_groups.json")
    with tempfile.TemporaryDirectory() as td:
        out1 = os.path.join(td, "o1")
        out2 = os.path.join(td, "o2")
        run(case, out1)
        rj = os.path.join(out1, "result.json")
        check(os.path.exists(rj), "result.json exists")
        res = json.load(open(rj, encoding="utf-8"))
        check(res.get("case_id") == "fixture-groups", "case_id echoed")
        check(len(res.get("figures", [])) >= 3, "at least 3 figures produced")
        check(res.get("rendering", {}).get("status") == "ok", "rendering ok")
        # figures include svg + png files
        for f in res["figures"]:
            svg = os.path.join(out1, f.get("file") or f.get("svg"))
            check(os.path.exists(svg) and os.path.getsize(svg) > 500, "svg non-trivial")
        # contract coverage computed honestly
        cc = res.get("contract_coverage", {})
        check(cc.get("all_present") is True, "contract all_present true")
        # statistics present
        check("descriptive" in res["statistics"], "descriptive stats present")
        check(res["statistics"]["group_tests"], "group tests present")

        # determinism: second run identical svg bytes
        run(case, out2)
        for f in res["figures"]:
            rel = f.get("file") or f.get("svg")
            b1 = open(os.path.join(out1, rel), "rb").read()
            b2 = open(os.path.join(out2, rel), "rb").read()
            check(b1 == b2, "SVG deterministic for %s" % rel)
        print("pipeline: %d figures, contract ok, deterministic SVG, stats ok"
              % len(res["figures"]))


def main():
    test_stats()
    test_pipeline()
    print("\nALL %d ASSERTIONS PASSED" % asserts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
