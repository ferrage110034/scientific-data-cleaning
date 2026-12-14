# 数据质量报告模板

> 报告数字必须与 `quality.json` 及清洗后表逐字段一致。以下为占位模板，实际值由 `clean.py` 生成。

## 案例标识

- case_id: `{{case_id}}`
- 输入记录数: `{{input_records}}`
- 输出记录数: `{{output_records}}`
- 运行状态: `{{status}}`

## 字段级问题清单

| 字段 | 缺失数 | 缺失率 | 异常条数 | 重复组 | 单位转换数 | 处置 |
|-|-|-|-|-|-|-|
| {{#each fields}} {{name}} {{missing}} {{rate}} {{outliers}} {{dup}} {{conv}} {{action}} {{/each}} |

## 处理动作汇总

- 缺失值：标记 `missing`（不填补、不推断）。
- 异常值：物理上下限违反 → 标记 `out_of_physical_range`；IQR 超出 → 标记 `iqr_outlier`（提示性）。
- 重复记录：按主键合并，策略 `{{duplicate_policy}}`，保留依据写入 `changes.jsonl`。
- 单位转换：原始列 `_raw` 保留，转换列带目标单位与因子。

## 影响范围

- 受影响字段：`{{affected_fields}}`
- 被删除记录：`{{removed_records}}`
- 待人工核对：`{{manual_review}}`

## 不确定性声明

- 分布诊断（IQR / z-score）在样本量 < 4 时不可用，改用硬性物理上下限。
- 编码乱码导致主键无法对齐时，标记为"待人工核对"，不强制合并。
