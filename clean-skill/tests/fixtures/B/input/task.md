# B | 转录版本与主键冲突

材料为虚构的已发表监测汇总表及更正补充表，无个体数据。按下列字典和工作单处理。源表只读。禁止以同组其他数值填补、取平均或猜测站点。

B1. records.tsv 中 rid 为稳定记录标识；site 只允许 trim + casefold 后与 sites.csv 的 alias 精确连接，输出 site_id 原串，禁止去零、删连字符或模糊合并。period 和 stat 区分季度、均值和标准差。业务键 (site_id,period,stat)。ref 首个冒号前为 editions.csv 的 prefix，priority 越大越优。两张维表都必须多对一，未知站点标 unknown_site 并停止该行后续处理。

B2. printed 是汇总浓度或标准差，目标 mg/L，g/L 乘 1000，μg/mL 与 mg/L 等值。ND 标 not_detected、保持非数值；零有效。mean 范围 [0,20]、SD 范围 [0,2]，超限标 invalid_range。先映射和逐行质控，再用全部有效候选裁决，低优先级有效数可独立入选，不修改无效原行。

B3. 每键只比较最高有效优先级。若该层有不同数值，整个有效组标 conflict，不选任何值；否则以该层 rid 字典序最小者为 selected。其余有效候选与赢家等值标 equivalent，不等值标 superseded。无效行保持原处置，不进入有效组。仅有一条有效记录也可入选。不因输入顺序改变裁决。

B4. 输出到同级 output：selected.tsv 表头 `site_id,period,stat,mg_L,rid,ref`；lineage.csv 每原行一次，表头 `rid,ref,raw,raw_unit,site_id,priority,normalized,decision,winner,rule`，raw 是 printed 原串，normalized 保留已换算的越界值，其他不可解析或未知站点留空，winner 仅 selected（自身）、equivalent、superseded 填入；rule 为相应 B 编号。groups.json 为至少两条有效候选的组列表，每组含 key（三元素数组）、members（有效 rid 列表）、winner（可 null）、reason。qc.md 按原记录计各去向、按组计冲突，解释同键无法合并及版本取舍。另存输入快照。

B5. result.json 严格按 case.json 嵌套，sources 覆盖三个数据文件。unresolved 仅含 conflict、unknown_site、invalid_range 的 rid；有待核为 partial；资料缺失或失败另说明。提交可复跑脚本 `python replay.py INPUT_DIR NEW_OUTPUT_DIR`。输出 UTF-8，路径相对 output。所有数据均为合成示例。
