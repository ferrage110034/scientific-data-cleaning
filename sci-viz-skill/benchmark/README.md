# sci-viz-skill 基线对照（baseline vs Skill）

Deterministic known-answer benchmark on a bundled synthetic fixture (tests/fixtures/groups.csv). Baseline = naive one-bar-chart script (no normality check, no captions, no grayscale, no contract check). Skill = sci-viz-skill. Same input, same Python.

## 判据打分

| 判据 | 朴素基线 | 本 Skill |
|---|---:|---:|
| 分布直方图产出 | 0 | 1 |
| 分组箱线图产出 | 0 | 1 |
| 相关散点产出 | 0 | 1 |
| 正态性诊断(Q-Q / K2) | 0 | 1 |
| 每张图都有图注 | 0 | 1 |
| 每张图都有选型理由 | 0 | 1 |
| 灰度/色盲可分性检查 | 0 | 1 |
| 依正态性选检验(ANOVA/Kruskal) | 0 | 1 |
| 逐项核对平台契约(实算) | 0 | 1 |
| 两次运行字节一致 | 0 | 1 |
| **合计** | **0/10** | **10/10** |

本 Skill：**10/10（100.0%）**；朴素基线：0/10（0.0%）；差 **+100.0** 项。

注意事项：Local synthetic fixture only; not a platform score and not a live LLM-agent comparison.
