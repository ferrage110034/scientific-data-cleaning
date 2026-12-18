# C | 公布占比的分母审计

这是合成的已发表汇总数字转录，不能把各单元格当成个体。按 dictionary.json 解析数据。总的原则：只判断，不用计数回填或改写公布比例，不跨行汇总人口比例，不做显著性检验。

每行按下列优先顺序分配一个主状态。比较时用精确算术，先换算再质控，不得先舍入。键和原始字符串必须保留。

C1. share 缺失为 missing，以 < 开始为 censored；标度没有映射为 unknown_scale；换算为 % 后超界为 out_of_range。以上都不保留，也不算可比较。

C2. 公布占比已知且合法时，total=0 或 hits>total 为 bad_counts，隔离。若计数存在 NA 且未触发 bad_counts，为 unverifiable，保留公布占比并提示未核，不可反算计数。

C3. 余下为可比较行。比较 |公布百分数 − 100×hits/total| 与字典中的百分点容差。小于等于容差为 consistent 并保留，大于为 conflict 并隔离。保留公布值，不能用反算值替代。所有已隔离的行也必须可追溯。

C4. 只读 input，交付同级 output。rates.csv 仅保留行，表头 `cell,region,reported_pct,state,ref`。decisions.jsonl 全覆盖，逐条含 cell、raw（原行对象）、ref、rule（C 编号）、state、retain（布尔）、reported_pct（百分数或 null，保留可解析的超限数）、abs_gap_pp（仅可比较行填数，误差允许 0.000001，其他 null）。qc.json 包含 result.json 中 qc 的全部字段，另含 state_counts、missing_share_rate 和 field_missing_counts（各原字段空串或 NA 的数量，删失不算缺失）。n_conflicts 仅指 conflict；conflict_rate 的分母是可比较行数，missing_share_rate 的分母是全部原行，分母为零时率为 null。率为 0 至 1 的数，绝对误差不超过 0.000001。

C5. result.json 服从 case.json，文件列表用相对路径，qc 与 qc.json 对应字段同值；sources 至少覆盖源表和字典。存在 conflict、bad_counts、unknown_scale 或 out_of_range 时标 partial，并说明哪些记录不能下结论。report.md 写清两个率的分子分母、可用集合与无法核验的限制。另存原始快照，提供可独立运行的 `python replay.py INPUT_DIR NEW_OUTPUT_DIR`，输出 UTF-8，原表不可修改。
