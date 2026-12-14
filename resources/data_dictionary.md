# 数据字典模板（字段语义与约束）

每个案例必须提供一张数据字典，至少包含以下列：`name`（字段名）、`semantic`（语义）、
`unit`（单位）、`missing_code`（缺失编码列表）、`physical_limits`（物理上下限，可选）、
`allow_zero`（是否允许真值 0，可选）、`primary_key`（是否为主键）。

## 示例字段定义

| name | semantic | unit | missing_code | physical_limits | allow_zero | primary_key |
|-|-|-|-|-|-|-|
| sample_id | 样品编号 | - | [""] | null | false | true |
| timestamp | 采集时间 | ISO8601 | [""] | null | false | true |
| concentration | 浓度 | mg/L | [""," ","-","-999","<LOD","nd"] | [0, 1000] | false | false |
| temperature | 温度 | °C | ["","NA"] | [-20, 80] | true | false |
| ph | pH 值 | - | [""," ","N/A"] | [0, 14] | false | false |
| note | 备注 | - | [""] | null | true | false |

## 字段语义说明

- `concentration`：仪器检测浓度。若字典标注 `detection_limit` 且值写作 `<LOD`，
  则保留为字符串 `"<LOD"` 并打标为"低于检出限"，**不替换为 0**。
- `temperature`：允许真值 0（冰水混合物），缺失编码为 `""` 和 `"NA"`。
- `ph`：pH 的物理上下限为 [0, 14]，超出即标记为"超出物理范围"。
- `sample_id` + `timestamp` 组成真实主键；同一主键出现多次时按 `duplicate_policy` 处理。
