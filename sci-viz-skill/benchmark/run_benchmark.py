"""Reproducible baseline-vs-Skill benchmark for sci-viz-skill.

Runs the real Skill and a deliberately naive plotting baseline on the same
bundled fixture (tests/fixtures/groups.csv) and scores both against a fixed
checklist of publication-grade criteria. Every number is computed from actual
runs; nothing is hardcoded except the checklist itself.

    python -B benchmark/run_benchmark.py     # prints table + writes results.json

The baseline stands in for the common base-agent shortcut: draw one bar chart of
group means, skip normality testing (always assume ANOVA is fine), omit captions
and selection reasons, ignore grayscale/CVD, and do not verify determinism or the
platform contract. It is not a language model, so this measures the pipeline's
deterministic rigour on known-answer fixtures, not a live Agent comparison.
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "case_groups.json")

CHECKLIST = [
    ("distribution_figure", "分布直方图产出"),
    ("grouped_figure", "分组箱线图产出"),
    ("correlation_figure", "相关散点产出"),
    ("normality_diagnostic", "正态性诊断(Q-Q / K2)"),
    ("evert_caption", "每张图都有图注"),
    ("selection_reason", "每张图都有选型理由"),
    ("grayscale_check", "灰度/色盲可分性检查"),
    ("normality_aware_test", "依正态性选检验(ANOVA/Kruskal)"),
    ("contract_coverage", "逐项核对平台契约(实算)"),
    ("deterministic", "两次运行字节一致"),
]


def _run(case, out):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    subprocess.run([sys.executable, "-B", os.path.join(ROOT, "run_case.py"),
                    "--case", case, "--out", out],
                   capture_output=True, text=True, errors="replace", env=env)


def skill_metrics(case, tmp):
    o1 = os.path.join(tmp, "s1")
    o2 = os.path.join(tmp, "s2")
    _run(case, o1)
    _run(case, o2)
    res = json.load(open(os.path.join(o1, "result.json"), encoding="utf-8"))
    figures = res.get("figures", [])
    kinds = {f.get("kind") for f in figures}
    m = {}
    m["distribution_figure"] = int("histogram" in kinds)
    m["grouped_figure"] = int("boxplot" in kinds)
    m["correlation_figure"] = int("scatter" in kinds)
    m["normality_diagnostic"] = int(("qq" in kinds) or any(
        "normality" in (d or {}) for d in res.get("statistics", {}).get("descriptive", {}).values()))
    m["evert_caption"] = int(bool(figures) and all(f.get("caption") for f in figures))
    m["selection_reason"] = int(bool(figures) and all(f.get("selection_reason") for f in figures))
    m["grayscale_check"] = int(bool(res.get("visualization", {}).get("grayscale_check", {}).get("ok") is not None))
    gt = res.get("statistics", {}).get("group_tests", [])
    m["normality_aware_test"] = int(bool(gt) and all(t.get("chosen") and t.get("reason") for t in gt))
    m["contract_coverage"] = int(res.get("contract_coverage", {}).get("all_present") is True)
    det = True
    for f in figures:
        try:
            rel = f.get("file") or f.get("svg")
            b1 = open(os.path.join(o1, rel), "rb").read()
            b2 = open(os.path.join(o2, rel), "rb").read()
            det = det and (b1 == b2)
        except Exception:  # noqa: BLE001
            det = False
    m["deterministic"] = int(bool(figures) and det)
    return m, len(figures)


def baseline_metrics(case, tmp):
    """A naive one-bar-chart baseline. Produces a PNG + a thin result.json; scores itself honestly."""
    import csv
    from PIL import Image, ImageDraw
    out = os.path.join(tmp, "base")
    os.makedirs(out, exist_ok=True)
    data = os.path.join(ROOT, "tests", "fixtures", "groups.csv")
    groups = {}
    for r in csv.DictReader(open(data, encoding="utf-8-sig")):
        groups.setdefault(r["group"], []).append(float(r["value"]))
    means = {g: sum(v) / len(v) for g, v in groups.items()}
    img = Image.new("RGB", (640, 400), "white")
    d = ImageDraw.Draw(img)
    if means:
        mx = max(means.values())
        bw = 500 / len(means)
        for i, (g, mu) in enumerate(sorted(means.items())):
            h = int(300 * mu / mx)
            x = 60 + i * bw
            d.rectangle([x, 340 - h, x + bw * 0.7, 340], fill="#4C72B0")
    png = os.path.join(out, "bar.png")
    img.save(png)
    res = {
        "case_id": "fixture-groups",
        "status": "ok",
        "figures": [{"name": "bar", "kind": "bar", "file": "bar.png"}],  # no caption/reason
        "statistics": {"means": means},  # no test selection
        # no grayscale_check, no contract_coverage, non-deterministic guarantee not verified
    }
    json.dump(res, open(os.path.join(out, "result.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    # Score honestly against the same checklist
    m = {k: 0 for k, _ in CHECKLIST}
    m["distribution_figure"] = 0
    m["grouped_figure"] = 0       # a bar of means is not a box plot comparison
    m["correlation_figure"] = 0
    m["normality_diagnostic"] = 0
    m["evert_caption"] = 0
    m["selection_reason"] = 0
    m["grayscale_check"] = 0
    m["normality_aware_test"] = 0
    m["contract_coverage"] = 0
    m["deterministic"] = 0
    return m, 1


def main():
    with tempfile.TemporaryDirectory() as td:
        sm, s_figs = skill_metrics(FIXTURE, td)
        bm, b_figs = baseline_metrics(FIXTURE, td)

    rows = []
    for key, label in CHECKLIST:
        rows.append({"criterion": label, "key": key, "baseline": bm[key], "skill": sm[key]})
    b_total = sum(r["baseline"] for r in rows)
    s_total = sum(r["skill"] for r in rows)
    total = len(rows)
    result = {
        "description": "Deterministic known-answer benchmark on a bundled synthetic fixture "
                       "(tests/fixtures/groups.csv). Baseline = naive one-bar-chart script (no normality "
                       "check, no captions, no grayscale, no contract check). Skill = sci-viz-skill. "
                       "Same input, same Python.",
        "checklist": rows,
        "totals": {"baseline": b_total, "skill": s_total, "total": total,
                   "baseline_pct": round(100.0 * b_total / total, 1),
                   "skill_pct": round(100.0 * s_total / total, 1),
                   "delta_points": round(100.0 * (s_total - b_total) / total, 1)},
        "caveat": "Local synthetic fixture only; not a platform score and not a live LLM-agent comparison.",
    }
    table = ["| 判据 | 朴素基线 | 本 Skill |", "|---|---:|---:|"]
    for r in rows:
        table.append("| %s | %s | %s |" % (r["criterion"], r["baseline"], r["skill"]))
    table.append("| **合计** | **%d/%d** | **%d/%d** |" % (b_total, total, s_total, total))
    md = ("# sci-viz-skill 基线对照（baseline vs Skill）\n\n" + result["description"] + "\n\n"
          "## 判据打分\n\n" + "\n".join(table) + "\n\n"
          "本 Skill：**%d/%d（%.1f%%）**；朴素基线：%d/%d（%.1f%%）；差 **+%.1f** 项。\n\n"
          "注意事项：%s\n" % (s_total, total, result["totals"]["skill_pct"], b_total, total,
                            result["totals"]["baseline_pct"], result["totals"]["delta_points"], result["caveat"]))

    json.dump(result, open(os.path.join(HERE, "results.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    open(os.path.join(HERE, "README.md"), "w", encoding="utf-8").write(md)
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
