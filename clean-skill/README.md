# research-data-cleaning

科研汇总表 → 可复核的清洗账本 + 可用的下游统计。

版本 1.1.3 · Python 3.9+ · 仅标准库 · PNG 需 Pillow（缺失自动降级为仅 SVG）

## 它解决什么问题

科研数据进入分析前往往很脏：缺失码有的写空格、有的写 `-999`；同一指标在两张表里重复；
单位一处 mg/L 一处 μg/mL；越界值可能是真高值也可能是加样失误；报告最后一页的数字和清洗后的表对不上。
这些单看都不难，但必须**一次做对、反复做对，并且让别人能逐格核对**。

本 Skill 把这条链做成确定性流水线：读规则 → 逐格判定 → 去重裁决 → 比例核对 → 下游统计 → 质量报告 → 出图。

## 快速开始

```bash
python -B run.py /input/case.json --out /app/output
```

最小调用示例（`example.json` 是随包示例，非正式答案）：

```bash
python -B run.py example.json --out demo
# {"status": "ok", "cells": 4, "kept": 3, "issues": []}
```

## 输入

- **case.json**：`case_id`、数据表路径（`records` 内联或 `file`）、可选的 `plan`（含 `metrics`/`measures`/`key`/`joins`）、`output_contract`。
- **数据表**：CSV/TSV；`encoding` 默认 `utf-8-sig`；`delimiter` 自动；`decimal` 可为 `.` 或 `,`。
- **字典/工作单**：通过 `metrics[].source` 记录规则出处（文件/页/规则编号）。

## 输出

| 文件 | 内容 |
|---|---|
| `result.json` | case_id、status、sources、evidence、change_log、uncertainty、quality、statistics、data_quality、main_result、rendering、provenance |
| `cells.csv` | 完整账本（一格一行）：原值、单位、状态、动作、winner |
| `cleaned.csv` | 仅 `keep` 行 |
| `audit.jsonl` | 逐格证据：原行、规则位置、换算因子、状态、胜者 |
| `qc.json` | 字段/指标级计数与比率 |
| `figures/fig_missing_rate.png/.svg` | 字段缺失率图 |
| `figures/fig_actions.png/.svg` | QC 动作/状态计数图 |
| `report.md` | 汇总报告（数字与 JSON 同源） |
| `contract-check.json` | 契约自检（缺口如实列出，不自我认证） |

### result.json 关键字段

- `statistics`：用**保留值**算出的 n/均值/SD/中位数/IQR/极值/95% CI，按指标分组；`basis` 说明只用 keep 行。
- `data_quality`：逐字段缺失数/缺失率/极值/IQR 离群/转换数/动作计数 + 重复组数 + 总量；
  `generated_from` 明写与 cells.csv 同源，**报告与表不会漂移**。
- `quality`：整体计数（cells/kept/missing/conversions/ratio_conflicts/actions/groups）。
- `uncertainty`：冲突、待核、无法解释的记录逐条列出。
- `contract_coverage`/`contract-check.json`：实算契约覆盖。

## 关键规则

1. **缺失不是 0**：未报告 / 录入缺失 / 删失（`<LOD`）/ 真值 0 分开计数，绝不插补。
2. **绝对量 vs 区间量**：温度均值用偏移，标准差/温差不用；同一个单位列对两类指标规则不同。
3. **单位换算用 `[a,b]`**：`y = a*x + b`，全程 `Decimal`，记下因子；目标单位映射到自身 `[1,0]`。
4. **越界隔离不改写**：超出换算后 `bounds` 的读数标 `out_of_range`，保留原串与换算值。
5. **去重按真实主键 + 优先级**：最高层一致取最小 id，不一致整组 `conflict`，低层 `superseded`；与输入行序无关。
6. **比例精确核对**：`Fraction` 比较 `|已报% − 100hits/total|` 与容差，记录精确 `gap`。
7. **报告与表同源**：`qc.json`、`data_quality`、`report.md` 全部由同一个账本算出。

## 自测与基线对照（可复跑）

```bash
python -B tests/selftest.py             # 端到端断言，全部应通过
python -B benchmark/run_benchmark.py    # 朴素基线 vs 本 Skill，写 benchmark/results.json
```

- `tests/selftest.py` 在三份合成工作单（含已知答案）上断言精确结果：A 的 14 个保留值与
  绝对/区间换算、B 的 7 条胜者与决策直方图及行序不变性、C 的保留集与 0.05/0.051 精确 gap；
  并验证 `statistics`/`data_quality` 与账本一致、两次运行结果相同。
- `benchmark/run_benchmark.py` 用相同输入对照「朴素通用脚本」（整行删除、统一偏移、
  留首行、不做比例核对、无逐记录证据）与本 Skill；结果写入 `benchmark/results.json`。
- 字段级规则全表见 `references/rules.md`。

## 失败与降级

- 数据文件缺失/不可解析 → 退出码 2，打印 `[ERROR]`，不留半成品。
- 字段无规则依据 → 隔离为 `review`，写入 `uncertainty`，不猜。
- 无可用保留值 → `status=partial`，说明覆盖不足。
- 无 Pillow → 仅出 SVG，`rendering.backend='svg-only'`。

## 限制

- 只处理**汇总表/转录表**；不做个体样本插补、总体推断、统计建模。
- 近似重复只按显式 `fold`/`aliases` 归一，不做模糊合并。
- 中文轴标签未内置 CJK 字体，QC 图默认用英文标签避免豆腐块。

## 版本与许可

- 版本 1.1.3，仅用于本挑战的固定案例评测。