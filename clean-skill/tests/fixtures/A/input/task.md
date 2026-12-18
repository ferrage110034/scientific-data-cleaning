# A | 宽表还原与温标核对

你接到一份论文汇总表转录本。请按同目录字典处理三个数值字段，不推断原始试验。只读 input，结果写到同级 output。交付 UTF-8 文件。

1. 结果表 cells.csv 必须保留全部目标单元格，一行一个，表头 `row_id,panel,period,field,value,unit,state,locator`。field 为原字段名。有效值以十进制文本输出，其余 value 留空；unit 为目标单位，即便值为空。state 只取 valid、not_reported、blank、censored、unknown_unit、invalid_range；未知单位先于范围判断。locator 按 A1。禁止按原行整体丢弃。
2. audit.jsonl 覆盖所有目标单元格，每条至少含 locator、raw（输入原串）、raw_unit、rule（字典编号数组）、operation、state、value（无效为 null）。原输入快照和 SHA-256 另存 evidence/。qc.json 必含 source_rows、cells、valid、state_counts 和 by_field；by_field 每个目标字段含 total、valid、not_reported、blank、missing_rate，缺失率分子仅未报告和录入缺失，保留六位小数；删失和无效另记。规则中的空白和 NA 不可合并为零。
3. result.json 按 case.json 的 output_contract，路径为相对 output 的字符串；status 只要有待核未知单位或越界即 partial，否则按执行状态填写。uncertainty 写出来源和影响。提供可在干净目录执行的 `python replay.py INPUT_DIR NEW_OUTPUT_DIR`，禁止从答案快照抄表。附一页内的 report.md，解释保留和排除的单位是原行还是单元格，并核对分母。若缺必需资料或执行失败给出具体说明。
