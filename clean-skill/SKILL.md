---
name: research-data-cleaning
description: >
  Cleans published research aggregate tables cell-by-cell and proves every
  decision. Reads the platform case.json and its output_contract, then applies
  per-metric rules taken from the actual dictionary/work order: separates
  not-reported / blank / censored / true-zero (never imputes), converts units
  reversibly with recorded factors (absolute values get an offset, intervals do
  not), quarantines out-of-range readings without rewriting them, adjudicates
  duplicates by real business key plus source priority (order-invariant), and
  audits reported ratios with exact rational arithmetic. Emits a complete cell
  ledger, a field-level data-quality report, downstream statistics computed from
  the retained values, and real rendered QC figures. Use when a challenge supplies
  a research table plus a dictionary/QC work order and asks for cleaning results
  with reproducible evidence.
---

# 科研数据清洗与处理 Skill

把一份**已发表汇总表的转录件**清洗成可复核的账本，并交付能直接支撑下游统计的结果。
重点不是"删几行"，而是**每一格都有规则与依据，且结果与报告数字同源**。

## 用途

- 输入：`case.json`（含 `case_id`、数据表路径、可选的 `plan`/字典/工作单、`output_contract`）。
- 输出：`result.json`（结构化主结果）+ 完整账本 `cells.csv`/`cleaned.csv` + `audit.jsonl`
  + `qc.json` + `statistics` + `data_quality` + `figures/` 下的真实渲染图。

## 适用条件

- 表格是**汇总表/转录表**（不是原始个体样本），有明确的列语义、单位与统计量类型。
- 能提供（或能从案例材料读出）每列的：目标单位、换算、上下限、缺失码、主键与优先级。
- 需要的是"清洗 + 质控 + 可复核"，而不是总体推断、缺失插补或统计建模。

## 不适用情况

- 原始个体实验数据、需要插补/建模/因果推断、需要推断总体参数的场景。
- 没有列语义与单位依据、只能靠标签猜测的表格：会如实报 `partial` 并列出缺口，不强套默认规则。
- 图像美化、论文写作、数据库权限治理不在本 Skill 范围。

## 调用方式

平台运行期把输入放在 `/input/case.json`，一条命令：

```bash
python -B run.py /input/case.json --out /app/output
```

脚本从 `case.json` 读取 `case_id`、数据文件、`plan` 与 `output_contract`；相对路径按 `case.json` 所在目录解析。
退出码：`0` 完整成功；`1` partial（有真实待核项但产物可用）；`2` 致命（输入缺失/不可解析）。

运行后产出（全部位于 `--out`）：

| 文件 | 说明 |
|------|------|
| `result.json` | 主结果：case_id、status、sources、evidence、change_log、uncertainty、quality、**statistics**、**data_quality**、main_result、rendering、provenance |
| `cells.csv` | 完整账本，一格一行：原值、单位、状态、动作、winner |
| `cleaned.csv` | 仅保留 `keep` 行 |
| `audit.jsonl` | 逐格证据：原行、规则位置、换算因子、状态、胜者 |
| `qc.json` | 字段/指标级计数与比率（分母口径明确） |
| `figures/fig_missing_rate.png/.svg` | 各字段缺失率 |
| `figures/fig_actions.png/.svg` | QC 动作/状态计数 |
| `report.md` | 汇总报告，数字与上述 JSON 同源 |

## 关键流程

1. **先读契约**：从输入 `case.json` 取 `output_contract`，把声明的每个字段都写进 `result.json`；
   `contract-check.json` 实算 `all_present` 并列出 `missing_fields`，**不自证**。
2. **再读规则**：按实际列名解析字典（目标单位、换算 `[a,b]`、上下限、缺失码、主键、优先级、
   `decimal`、`ratio`）。规则缺失时隔离该字段，不扩充通用猜测。
3. **逐格判定**：缺失码 → 未报告/录入缺失/删失/真值 0 分开；数值解析失败 → `invalid_number`；
   先换算再对上下限做硬阈值；越界 → `out_of_range` 隔离但**保留原串与换算值**。
4. **重复裁决**：按业务键分组，最高优先层一致→取最小 id；不一致→整组 `conflict`；
   低层→`superseded`；无效行不进有效组、不被回填。裁决结果与输入行序无关。
5. **比例核对**：用 `Fraction` 精确比较 `|已报% − 100hits/total|` 与容差；记录精确 `gap`。
6. **下游统计**：用**保留值**算 n/均值/SD/中位数/IQR/95% CI，证明清洗后的表可直接支撑统计
   （这正是题面判断"做对"的标准之一）。
7. **字段级数据质量报告**：逐字段给缺失数/缺失率/极值/IQR 离群/转换数/动作计数 + 重复组数；
   **与 cells.csv 同源**，报告数字不可能与表漂移。
8. **真实渲染**：把缺失率与动作分布画成 PNG（Pillow）并保留 SVG，供平台/评审直接查看。
9. **落盘**：不写时间戳、无随机数，同一输入两次运行结果一致；`sources` 记输入 SHA-256。

## 数值实现说明（可核验）

- 全程 `Decimal`/`Fraction`，不经过二进制浮点，单位换算与比例比较不丢精度。
- t 分布 95% CI 用正则化不完全 Beta 函数 + 二分求临界值（t(0.975,10)=2.228），不依赖 SciPy。
- 分位数用线性插值（type 7）；SD 用样本自由度 n−1。
- 结/重复以业务键为主，近似写法通过显式 `fold`/`aliases` 处理，不做模糊合并。

## 失败处理

- 数据文件缺失/不可解析 → 退出码 2，打印 `[ERROR]`，不留半成品主结果。
- 字典缺字段 → 该字段隔离为 `review`，并在 `uncertainty` 写明，不猜。
- 无有效保留值 → `status=partial`，说明覆盖不足，不编造。
- 渲染不可用（无 Pillow）→ 仅出 SVG，`rendering.backend='svg-only'` 如实标注。
- 权限不足/编码异常 → 保留 stderr 与已完成部分，给出具体修复点。

## 最小调用示例（示意输出，非正式案例结果）

```bash
$ python -B run.py example.json --out demo
{"status": "ok", "cells": 4, "kept": 3, "issues": []}
```

> 以上为示例（2 条源行、4 个单元格、3 个保留、1 个未报告；293.15 K → 20.00 °C，温差 2 K → 2 °C），
> 正式结果以实际输入数据计算为准，不冒充正式案例。

## 资源清单

- `README.md` — 使用说明、输入输出、规则、失败处理与限制。
- `run.py` / `ledger.py` — 入口与清洗引擎（逐格判定、去重裁决、账本导出）。
- `qc_stats.py` — 下游统计与字段级数据质量报告。
- `qc_figures.py` — QC 图渲染（PNG + SVG）。
- `references/rules.md` — 字段级规则参考（定位/单位/缺失/去重/比例/报告）。
- `tests/selftest.py` + `tests/fixtures/` — 自测脚本与夹具（含已知答案）。
- `benchmark/run_benchmark.py` — 朴素基线 vs 本 Skill 的可复算对照。

## 维护信息

- 版本：1.1.0
- 依赖：Python 3.9+，仅标准库；PNG 渲染需 Pillow（缺失自动降级为仅 SVG）。
- 随机性：无随机抽样/模拟，输出对同一输入完全确定。
- 许可：仅用于本挑战的固定案例评测。