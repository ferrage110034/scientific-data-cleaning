# sci-viz-skill

科研数据 → 可投稿图件与可复核证据。

版本 1.0.0 · Python 3.9+ · SVG 零依赖，PNG 需 Pillow（缺失自动降级为仅 SVG）

## 它解决什么问题

科研数据可视化的难点不是"画一张图"，而是从原始表到成图这条链每一环都不能错：
图表类型要匹配数据结构、坐标轴与单位要能对上源数据、配色要色盲与灰度可读、图注要能独立读懂、
导出要可复现。本 Skill 把这条链做成一条**确定性流水线**：读数据 → 统计 → 依证据选检验 → 出图 → 留证据。

## 快速开始

```bash
python run_case.py --case /input/case.json --out /app/output
```

`case.json` 示例（带分组列与契约）：

```json
{
  "case_id": "case-viz-iris",
  "data": "iris.csv",
  "group": "species",
  "task": "make publishable figures",
  "output_contract": {"required_fields": ["case_id", "status", "figures", "visualization", "statistics", "sources", "uncertainty", "provenance"]}
}
```

## 输入

- **数据表**：CSV/TSV，带或不带表头均可；分隔符自动识别；`utf-8-sig` 读取。也支持 JSON 数组与 SQLite 数据库（`.db/.sqlite`，自动选行数最多的表）。
  - 无表头且列数匹配时套用已知列名（Iris=5 列、Wine=14 列、Concrete=9 列）。
- **case.json**：`case_id`、`data`（相对 case.json 解析）、`group`（可选）、`output_contract`（权威）。

## 输出

| 文件 | 内容 |
|---|---|
| `result.json` | `case_id`、`status`、`figures[]`、`visualization`、`statistics`、`sources`、`evidence`、`change_log`、`uncertainty`、`provenance`、`contract_coverage` |
| `figures/fig1_distribution.svg/.png` | 分组分布直方图 |
| `figures/fig2_grouped_comparison.svg/.png` | 分组箱线图（IQR + 须 + 抖动散点 + 中位线） |
| `figures/fig3_correlation.svg/.png` | 相关散点 + OLS 拟合 + r/p |
| `figures/fig4_qq_normality.svg/.png` | 正态 Q-Q |
| `figures/fig5_grouped_means_ci.svg/.png` | 分组均值 + 95% CI 误差线 + 显著性括号 |

### result.json 关键字段

- `figures`：每张图的 name/kind/file/png/caption。
- `visualization.chart_selection`：每张图的选型理由（为什么用箱线图而不是柱状图，等等）。
- `visualization.grayscale_check`：各系列灰度亮度与灰度可分性。
- `statistics.descriptive`：每个数值列 n/均值/SD/中位数/IQR/偏度/峰度/95% CI + 正态性 K² 与 p。
- `statistics.group_tests`：ANOVA(F) 与 Kruskal(H) 两套结果 + `chosen` + `reason`。
- `statistics.correlations`：Pearson r、p、Spearman ρ。
- `data_quality`：字段级数据质量报告（缺失数/缺失率/极值/IQR 离群数/水平数/处理动作）+ 重复行统计；缺失只标记、不插补。
- `visualization.panel_labels`：面板编号。
- `sources`：数据表路径与 SHA-256。
- `contract_coverage`：逐项核对平台契约，实算 `all_present`。

## 方法

1. 分类：可解析为数值比例 ≥90% → 数值列，否则分类列。
2. 正态性：D'Agostino-Pearson K²（n≥8）；p>0.05 视为正态。
3. 组间检验：全组正态 → ANOVA；否则 → Kruskal-Wallis（含结校正）。理由写进 `reason`。
4. 相关：Pearson（线性）+ Spearman（秩，抗离群）。
5. 图型规则：分布→直方图；分类×连续→箱线图；连续×连续→散点+拟合；正态性→Q-Q。

## 自测与基线对照（可复跑）

```bash
python -B tests/selftest.py            # 统计与图形断言，全部应通过
python -B benchmark/run_benchmark.py   # 朴素基线 vs 本 Skill，写 benchmark/results.json
```

- `tests/selftest.py` 在 `tests/fixtures/`（含已知答案的小表）上校验：均值/SD/分位数、t 临界值、ANOVA 与
  Kruskal 的统计量与 p、Pearson r、正态性判定，以及图形输出的存在性与确定性（两次 SVG 字节一致）。
- `benchmark/run_benchmark.py` 在相同输入上对照「朴素绘图脚本（默认图型、浮点近似、无正态性检查、
  灰度不友好）」与「本 Skill」，产出可复算的对照数字。详见 `benchmark/README.md`。
- 图表选型、编码、色彩、可读性、导出的完整规则见 `references/rules.md`。

## 失败与降级

- 数据文件缺失 → 退出码 2，写 status=error 的诚实结果。
- 无分组列 → 只做描述与相关，`uncertainty` 注明。
- 无 Pillow → 仅输出 SVG，`rendering.backend=svg-only` 并注明。
- 样本过少/方差为零 → 相关统计量记 null，不编造。

## 限制

- 不覆盖时间序列趋势、3D、地图、网络图。
- 不做统计建模/因果推断。
- 中文轴标签未内置 CJK 字体，默认用英文标签避免豆腐块；如需中文可在系统中安装字体后自行替换。
- 分类水平 >10 时跳过分组图。

## 版本与许可

- 版本 1.1.0，仅用于本挑战的固定案例评测。
