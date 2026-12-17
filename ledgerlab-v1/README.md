# LedgerLab 1.0 | 汇总表转录审计

供研究者或 Agent 按工作单使用。Python 3.9+，仅标准库，无网络、凭证或随机抽样。入口 `run.py` 调用 `ledger.py`。示例为自制合成表，不是正式答案。源码和规则以发布提交为版本依据。

```sh
python -B run.py example.json --out demo
python -B run.py example.json --out demo --verify
```

示例输出：2 条源行，4 个单元格，3 个可用，1 个未报告；第一行 293.15 K → 20.00 °C，温差 2 K → 2 °C。进入 demo 运行 `python -B run.py inputs/case.json --plan plan.json --out replay`，核对表和哈希。同一输出目录只允许字节一致的重跑；改输入请换新目录。

## 自测与基线对照（可复跑）

```sh
python -B tests/selftest.py        # 绑定夹具端到端断言，20 项全部通过
python -B benchmark/run_benchmark.py   # 朴素基线 vs 引擎，写 benchmark/results.json
```

- `tests/selftest.py` 在 `tests/fixtures/`（三份自制合成工作单，含已知答案）上运行引擎，断言精确结果：
  温度绝对量 vs 区间量、比例 0.05 与 0.051 边界、去重对输入行序不变，并验证契约校验器能发现
  删除嵌套字段 / 类型错误 / 篡改清洗值。
- `benchmark/run_benchmark.py` 用相同输入、相同标准库、精确十进制算术，对照「通用朴素脚本」与
  LedgerLab 引擎；结果写入 `benchmark/results.json` 和 `benchmark/README.md`。当前：引擎 28/28 正确、
  误纳 0；朴素基线 22/28、误纳 21。这些是本地合成夹具结果，不是平台分数。
- 字段级规则（定位、单位、缺失/删失、去重、比例核对）见 `references/rules.md`。

## 从实际输入建规则

`python -B run.py CASE --plan PLAN --out DIR`。CASE 是真实案例，不必改写；独立 PLAN 传入示例中 plan 对象。省略 --plan 只适用于本身提供 plan 的输入。`records` 仅适合内联字符串表；用文件时去掉 records，填 `file`（相对 CASE 的路径）、`encoding`（默认 utf-8-sig）、`delimiter`（默认按 CSV/TSV）。`materials` 加入要随证据归档的字典、工作单和源文件路径。不要把凭证或无关文件当材料。原始输入只读。多个事实表分别跑，必要时按工作单先合并并保留原始文件位置和适配程序。

|规则|约束和用途|
|---|---|
|source、metrics 下的 source|工作单及各指标的证据定位，如文件、页、规则编号。|
|id、ref、key|唯一记录字段、原表行位置、业务键列数组。无 id 时用从 1 开始的记录序号，依赖稳定裁决时须提供持久 ID。引擎自动追加指标。|
|measures|宽表用多个 `{value, metric, unit_col}`；长表用 `{value, metric_col, unit_col}`。unit 可代替 unit_col，仅限字典给出整列单位。metric_aliases 仅列经授权的指标别名。|
|metrics|每个指标必须给 target、units 和 source。units 以源单位为键，值为 `[a,b]` 即 y=ax+b。系数和阈值宜用十进制字符串；区分大小写，aliases 仅做显式映射。`bounds` 是换算后闭区间，可用 null 放开一端；`warn` 为软区间，`integer`、`no_zero` 为可选布尔量。|
|missing、decimal|各指标的 missing 是原码到状态名的映射，先去首尾空格，不改大小写；空值、删失、无效格式、未知单位独立标记。decimal 默认点，逗号须指定 `","`；不猜千分位。|
|joins|可选维表数组。例如 `{"file":"sites.csv","source":"site","on":"alias","take":"code","as":"site_id","fold":true}`。fold 只在授权列 trim 和大小写折叠；prefix 可按分隔符取左段。多对一；键重复停止，未匹配隔离。|
|priority、compare、eligible_only|priority 指向整数优先级列，高者优先；同层换算值、单位和 compare 列一致才选最小字符串 id，否则全部有效候选冲突。默认混有无效记录的组暂缓；仅当工作单授权时设 eligible_only 为 true，仅对有效行裁决。无效行永不被赢家回填。|
|ratio|指标内可设 `{"numerator":"a","denominator":"n","scale":"100","tolerance":"0.05","keep_unverified":true,"missing":["NA",""]}`。用精确分数比较已报告值与 a/n×scale，仅限非负整数计数，零分母、分子过大或不符容差隔离。gap 是精确分数字符串；不以核验值覆盖报告值。|
|bindings|可将真实结果投影到新字段，例如 `{"counts":{"n":"$quality.kept"},"lineage":"$change_log"}`。$ 后为已有字段的点路径。禁止虚构临床或科研值。保留字段不允许覆盖。|

## 看结果

`cells.csv` 是完整账本，`cleaned.csv` 只含 keep。`audit.jsonl` 含原行、维表映射、规则位置、数值候选、因子与偏移、状态及胜者；非保留行的最终值为空，候选只作核验。`qc.json` 按字段和指标给出总数、原始缺失率、格式/单位转换、状态、动作与重复组。缺失率以原始目标格为分母（不含删失在分子内）；比例冲突率以已比较格为分母；零分母为 null。转换、问题状态在裁决前计算，处置互斥，不能把两类计数相加。`report.md` 为摘要，`result.json` 含复跑命令、哈希和限制。无适用输出契约时 contract-check.json 标识未检查。

`--check` 用原案例独立检查最终 result.json 的 case_id、required_fields、required、常见类型、枚举、嵌套映射与显式文件路径。非完整 JSON Schema 实现，不自动解释自然语言或验证科学结论；未识别项必须回读工作单人工核对。`--verify` 用于未改结构的账本，重读哈希、去向、计数和数值。错误码 2 表示执行失败而非检测出异常值。权限不足、重复表头、坏编码先纠正输入适配；不要直接改源文件。维护新规则时至少测试正例、反例、边界及重排行序，保留输入版次。
