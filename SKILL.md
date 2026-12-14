---
name: scientific-data-cleaning
description: >
  A Skill for cleaning and processing scientific research data.
  Reads a data dictionary, field semantics and constraints, then performs
  missing-value handling (marking, never imputing), outlier detection
  (physical limits + distribution diagnostics), duplicate identification
  (real primary keys, tolerating case/space/unit mismatches), format and
  unit conversion, and field-level data quality reporting.
  Designed to run on the 3 fixed cases of the "科研数据清洗与处理"
  challenge; preserves original values, rules, results and audit trails
  so every cleaning decision can be re-checked record by record.
---

# 科研数据清洗与处理 Skill

## 用途

把一台仪器 / 一份调查 / 一次实验导出的"脏"原始表，清洗成可直接用于下游统计的干净表，
同时生成字段级质量报告与完整的变更审计（change log）。**不填充任何缺失的真实观测值，
不推断总体统计量**——缺失、未检出、低于检出限、录入缺失与真值 0 一律保留原值并打标。

## 适用条件

- 输入为结构化表格（CSV / TSV / Excel / JSON），附一张数据字典（data dictionary）。
- 字典包含字段名、语义、单位、合法取值范围、缺失编码、是否允许为 0。
- 同一对象可能在多个表中出现（不同单位、不同列名、不同时间粒度）。
- 不保证覆盖：非表格数据、图像像素级数据、需要统计建模 / 假设检验 / 预测的场景。

## 不适用情况

- 数据字典缺失且无法从列名可靠推断语义时：停止并要求人工确认，不静默猜测。
- 样本量过小（< 5 条有效记录）时，分布诊断（IQR / z-score）不可靠，改用硬性物理上下限。
- 编码乱码导致主键无法对齐时，标记为"待人工核对"，不强制合并。

## 调用方式

```
python scripts/clean.py \
  --input <原始表路径> \
  --dictionary <数据字典路径> \
  --rules <规则配置路径> \
  --work-dir <工作目录> \
  --out <清洗结果目录>
```

运行后产出（全部位于 `--out`）：

| 文件 | 说明 |
|------|------|
| `result.json` | 结构化结果：case_id、输入标识、主结果、证据来源、运行状态、不确定性 |
| `cleaned/<case_id>.csv` | 清洗后的表（保留原始行号列 `_orig_row`） |
| `quality/<case_id>.json` | 字段级质量报告：缺失率、异常条数、重复组、转换记录 |
| `changes/<case_id>.jsonl` | 逐记录变更日志：哪些值被保留 / 改过 / 删除 / 标记 |
| `report.md` | 人类可读的质量报告（数字与 `quality/*.json` 一致） |

## 关键流程

1. **读取与校验**：读原始表 + 数据字典 + 规则配置；校验字典字段是否覆盖表头。
2. **缺失值处理**：按字典中的"缺失编码"识别缺失；区分"未检测 / 低于检出限 / 录入缺失 / 真值 0"；**只标记，不填补**。
3. **异常值处理**：先查字典的物理上下限 → 超出即标"超出物理范围"；再用 IQR / z-score 做分布诊断；保留、剔除或盖帽的理由写入报告。
4. **重复记录识别**：用字典指定的真实主键（样品编号 / 时间戳 / 受试者标识）；容忍大小写、首尾空格、单位写法不一致的近似重复；明确保留哪一条及依据。
5. **格式与单位转换**：按字典的单位规则转换；记录映射表；保证可逆或留逆向映射；不静默丢精度。
6. **质量报告**：字段级问题清单（缺失率、异常条数、重复组、转换记录）+ 处理动作 + 影响范围；报告数字与结果表逐字段核对一致。
7. **审计输出**：`result.json` 含 `case_id` 与全部输出契约字段；`changes/*.jsonl` 可逐记录复算。

## 字段级规则（内联配置，详见 `resources/unit_rules.md` 与 `resources/data_dictionary.md`）

- 缺失编码：`""`、`" "`、`"-"`、`"-999"`、`"NA"`、`"N/A"`、`"<LOD"`、`"nd"`、`"not detected"`。
- 真值 0 与"未检测"不可混淆：浓度类字段若字典标注 `detection_limit`，则 `<LOD` 保留为字符串并打标。
- 异常判据：硬性物理上下限优先；软性分布判据（IQR 1.5× / |z|>3）仅作提示，最终处置写入报告。
- 去重主键：优先使用字典主键；无主键时组合"业务唯一键"并给出不确定性。
- 单位转换：mg/L ↔ μg/mL 为 1000 倍；转换前后均保留原始列（`_raw` 后缀）与转换列。

## 失败处理

- 文件不存在 / 编码无法识别 → 退出码 2，`result.json` 状态为 `error`，不生成任何输出。
- 字典字段不覆盖表头 → 退出码 3，列出缺失字段，要求补充字典。
- 空表 / 全列缺失 → 生成空结果 + 明确的 `warning` 状态与影响范围说明，不静默跳过。
- 主键冲突（同一主键对应不同内容）→ 保留冲突行并标记 `key_conflict`，不删除。

## 最小调用示例（示意输出，标注为示例）

```
$ python scripts/clean.py --input case_a.csv --dictionary dict_a.json --rules rules.yaml --out ./out
[OK] case_a: 1200 条记录 → 清洗后 1187 条（合并近似重复 13 条，标记缺失 26 条，异常 4 条）
```

> 以上为示例输出，正式运行以实际记录数为准。

## 资源清单

- `scripts/clean.py` — 主清洗脚本（纯 Python 3，标准库 + pandas）。
- `scripts/config.yaml` — 默认规则配置。
- `resources/data_dictionary.md` — 示例数据字典模板。
- `resources/unit_rules.md` — 单位与编码转换规则表。
- `resources/report_template.md` — 质量报告模板。

## 维护信息

- 作者：参赛 Skill 作者
- 版本：1.0.0
- 依赖：Python 3.9+、pandas（可选，无 pandas 时回退到标准库 csv）
- 许可证：与平台挑战条款一致，仅用于本挑战的 3 个固定案例。
