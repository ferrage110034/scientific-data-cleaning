---
name: sci-viz-skill
description: >
  Turns a research data table into publishable figures with verifiable evidence.
  Reads the platform case.json and its output_contract, infers numeric vs
  categorical columns, computes descriptive statistics (mean/SD/median/IQR/skew/
  kurtosis/95% CI), runs a correct normality check (D'Agostino-Pearson K2) that
  drives the choice between ANOVA and Kruskal-Wallis, computes Pearson/Spearman
  correlations, and renders four figures (distribution histogram, grouped box
  plot, correlation scatter with fit, normal Q-Q) as real vector SVG plus
  supersampled PNG. Every figure carries a caption, a chart-selection reason, and
  a colour-blind-safe palette that stays separable in grayscale. Use when a
  challenge supplies a data table and asks for publication-grade plots, captions
  and reproducible plotting evidence.
---

# sci-viz-skill

把一份科研数据表变成**可投稿的图件 + 可复核的证据**，而不是一段"建议用柱状图"的文字。
它真正读取数据、计算统计、绘制图形、导出矢量与位图，并把每一步写进 `result.json`。

## 用途

- 输入：一个 `case.json`（含 `data`/`dataset` 指向的数据表、可选的 `group` 分组列、可选的 `output_contract`）。
- 输出：`result.json`（结构化主结果）+ `figures/*.svg`（矢量）+ `figures/*.png`（2× 超采样位图）。
- 覆盖：分布、分组比较、相关、正态性诊断四类常见科研图，配套统计检验与图注。

## 适用条件

- 表格数据：至少一个连续数值列；若有 2–10 个水平的分组列可做组间比较，否则只做描述统计与相关。
- 支持带表头（`sepal_length,species`）与无表头（如 UCI Iris 的 5 列纯数字）两种形态；支持 CSV/TSV、JSON 数组、SQLite 数据库（`.db/.sqlite`，自动选行数最多的表）。
- 分隔符自动识别（`,` `;` `\t`），编码按 `utf-8-sig` 读取。

## 不适用情况

- 不生成 3D 图、地图、网络图、网络交互图；不做图像后期美化与版式设计。
- 不做统计建模/预测/因果推断；不做实验设计。
- 时间序列趋势图不在本版本覆盖（会退化为相关散点并如实标注）。
- 分类列超过 10 个水平时不做分组比较（颜色与可读性会失控），报告 `too_many_levels`。

## 调用方式

平台在运行期把输入放在 `/input/case.json`，一条命令即可：

```bash
python run_case.py --case /input/case.json --out /app/output
```

脚本从 `case.json` 读取 `case_id`、`data`、`group` 与 `output_contract`；`data` 为相对路径时按
`case.json` 所在目录解析。退出码：`0` 完整成功，`1` partial（有真实限制但已产出文件），`2` 致命（输入缺失）。

运行后产出（全部位于 `--out`）：

| 文件 | 说明 |
|------|------|
| `result.json` | 主结果：case_id、figures、visualization、statistics、sources、evidence、change_log、uncertainty、provenance、contract_coverage |
| `figures/fig1_distribution.svg/.png` | 分组分布直方图（计数） |
| `figures/fig2_grouped_comparison.svg/.png` | 分组箱线图（中位线、IQR、1.5×IQR 须、抖动散点） |
| `figures/fig3_correlation.svg/.png` | 相关散点 + 最小二乘拟合线 + r/p 标注 |
| `figures/fig4_qq_normality.svg/.png` | 正态 Q-Q 图（支撑 ANOVA vs Kruskal 的选择） |
| `figures/fig5_grouped_means_ci.svg/.png` | 分组均值 + 95% CI 误差线 + 显著性括号 |

## 关键流程

1. **读契约**：从输入 `case.json` 读取 `output_contract.required_fields`，逐项对照 `result.json`，
   实算 `contract_coverage.all_present`；无法产生的字段如实列入 `missing_fields`，不自证。
2. **读数据**：自动判表头/分隔符；无表头且列数匹配时套用已知数据集列名（Iris/Wine/Concrete），
   否则用 `col1..coln`。缺失单元格只统计、不插补。
3. **分类与统计**：按"可解析为数值比例 ≥ 90%"判定数值列；其余为分类列。
   每个数值列输出 n/均值/SD/中位数/分位数/IQR/极值/偏度 G1/峰度 G2/均值 95% CI；
   并用 **D'Agostino-Pearson K²** 做正态性检验。
4. **依证据选检验**：所有分组均通过正态（p>0.05）→ 单因素 ANOVA(F)；否则 → Kruskal-Wallis(H)。
   选择理由写入 `statistics.group_tests[].reason`。
5. **相关**：数值列两两给出 Pearson r、p 与 Spearman ρ。
6. **出图**：分布→直方图；分类×连续→箱线图 +（均值+95% CI 误差线+显著性括号）；连续×连续→散点+拟合；正态性→Q-Q。
   每张图同时写 SVG（矢量，零依赖）与 PNG（Pillow 2× 超采样），并配 `caption` 与 `selection_reason`；`visualization.panel_labels` 给出面板编号。
7. **数据质量报告**：`data_quality` 逐字段给出缺失数/缺失率/极值/IQR 离群数/水平数/处理动作，并统计重复行；缺失只标记与排除、从不插补。
8. **可读性**：配色用 Okabe-Ito 色盲友好色板，每个系列额外用不同 marker；`visualization.grayscale_check`
   给出各系列灰度亮度与可分性。坐标轴数值用"nice ticks"，标签用英文避免无中文字体时的豆腐块。
9. **落盘**：`result.json` + 图件；`sources` 记数据表 SHA-256；不写时间戳，保证两次运行字节一致（可复跑）。

## 数值实现说明（可核验）

- 全部统计量为纯 `math` 实现，不依赖 numpy/scipy；`tests/selftest.py` 用已知参考值逐项校验。
- t 分布 CDF 走正则化不完全 Beta 函数；t 临界值对 CDF 二分求根（t(0.975,df=10)=2.2281）。
- 卡方/F 尾概率用正则化不完全 Gamma / Beta。
- 偏度用校正 G1、峰度用校正 G2（正态≈0）；分位数用线性插值（type 7）。
- ANOVA 的 F 与 Kruskal-Wallis 的 H（含结校正）均为标准公式。

## 失败处理

- 数据文件缺失/无法解析 → 退出码 2，仍写一份诚实的 `result.json`（status=error），不写半成品图。
- 无分组列 → 跳过分组比较，只做描述与相关，并在 `uncertainty` 注明。
- 无可用数值列 → status=partial，`uncertainty` 说明原因，不产出假图。
- 某统计量无法计算（样本过少/方差为零）→ 记为 null 并注明，不编造数字。
- 分类水平过多（>10）→ 不做分组图，报告原因。

## 最小调用示例（示意输出，非正式案例结果）

```bash
$ python run_case.py --case /input/case.json --out /app/output
[OK] case-viz-iris: 4 figures, 4 numeric columns, status=ok
```

> 以上为示例，示意输出以实际输入数据为准，不冒充正式案例结果。

## 资源清单

- `README.md` — 使用说明、输入输出、方法、限制与自测。
- `scripts/viz.py` — 画布引擎：同一套图元同时输出 SVG 与 PNG（Pillow）。
- `scripts/charts.py` — 四类图的具体构建器。
- `scripts/statistics.py` — 纯标准库统计与分布函数。
- `references/rules.md` — 图表选择、编码、色彩与可读性、导出规格、图注模板规则表。
- `tests/selftest.py` + `tests/fixtures/` — 自测脚本与夹具（含已知答案）。
- `benchmark/run_benchmark.py` — 朴素基线 vs 本 Skill 的可复算对照。

## 维护信息

- 版本：1.1.0
- 依赖：Python 3.9+；SVG 零依赖；PNG 需要 Pillow（缺失时自动降级为仅 SVG 并如实标注）。
- 随机性：无随机抽样，输出对同一输入完全确定（两次运行字节一致）。
- 许可：仅用于本挑战的固定案例评测。
