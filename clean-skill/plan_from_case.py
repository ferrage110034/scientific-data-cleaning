"""Derive a cleaning plan from the case's own dictionary / work order.

The platform supplies a data table plus a dictionary (markdown or JSON) and a work
order; it does **not** supply this skill's internal `plan` structure. This module
builds a defensible plan from what the materials actually say, and records what was
inferred versus what was left undetermined, so a run without an explicit plan still
produces an honest ledger instead of crashing.

Design stance: when the dictionary does not state a rule, the column is *not*
silently treated as a quantity. It is either (a) recognised as an identifier /
label column and excluded from measurement, or (b) admitted as a measurement with
an explicit "conversion unknown -> identity, flagged" note. Guessing a physical
conversion from a unit name alone (e.g. assuming K->C) is never done.
"""
import json
import os
import re

DEFAULT_MISSING = ['', 'NA', 'N/A', 'na', 'n/a', 'ND', 'nd', '-', '--', 'null', 'NULL']

_SENT_SPLIT = re.compile(r'[。\n;；]+|(?<=[.!?])\s+')

# Columns that are identifiers/labels, not measurements.
_ID_NAME = re.compile(r'(?:^id$|row_?id$|^rid$|序号|主键|^source$|^ref$|locator|^note$|备注)', re.I)
_UNIT_NAME = re.compile(r'(?:^unit$|^units$|^u$|_unit$|unit$|单位|量纲|scale$)', re.I)
_LABEL_NAME = re.compile(r'(?:panel|period|group|batch|site|species|class|region|运行|分组|批次)', re.I)

# Unit families whose members are genuinely convertible, and the known offsets.
# Only used when the dictionary explicitly mentions the conversion quantity.
_CONV_HINT = re.compile(r'(?:减|减去|subtract|offsets?|offset by)\s*(-?\d+(?:\.\d+)?)', re.I)
_CONV_MULT = re.compile(r'(?:乘|乘以|times|multiply by)\s*(\d+(?:\.\d+)?)', re.I)
_IDENTITY_HINT = re.compile(r'(?:不变|相同|等值|等价|等同|same|identity|no change|不换算|'
                            r'equals?|equivalent|1\s*[:：]\s*1)', re.I)


def _read_text(path):
    return open(path, encoding='utf-8-sig', errors='replace').read()


def _tok(name):
    return re.compile(r'(?<![A-Za-z0-9_])' + re.escape(name) + r'(?![A-Za-z0-9_])', re.I)


def _find_target(sent):
    # "目标 °C"、"target C"、"target unit C" (a filler word 'unit' must not become the unit
    # when another token follows it). The key discriminator: a filler word is followed by
    # the real unit ("unit C"), whereas a unit literally named "unit" ends the phrase
    # ("目标 unit，" / "target unit.").
    m = re.search(r'(?:目标|target)\s*(?:为|是)?\s*[:：]?\s*([^\s，。,；;、]+)'
                  r'([，。,；;、]?\s*)([^\s，。,；;、]+)?', sent, re.I)
    if m:
        tok = m.group(1).strip()
        sep = (m.group(2) or '').strip()
        nxt = (m.group(3) or '').strip()
        if tok.lower() in ('unit', 'units', '单位', 'the', 'a', 'an'):
            # "target unit C" -> filler 'unit' followed by the real unit 'C'
            # "目标 unit，范围…" -> 'unit' is itself the unit (followed by punctuation)
            # "目标 unit 范围…" -> the following token is a keyword, not a unit
            if nxt and not sep and not re.match(r'(?:范围|允许|区间|目标|单位|allowed|range|'
                                               r'bounds?|limits?|missing)', nxt, re.I):
                return nxt
            return 'unit' if (sep or not nxt) else None
        return tok
    # Chinese dictionaries also write "单位 kg" / "单位是 kg" / "单位为 kg" /
    # "单位：kg" without the 目标/target keyword.
    m = re.search(r'单位\s*(?:为|是|[:：])?\s*([A-Za-z°%μ][^\s，。,；;、]{0,12})', sent)
    if m:
        tok = m.group(1).strip()
        if tok.lower() not in ('unit', 'units', '单位'):
            return tok
    # "unit: kg" / "unit = kg" in English prose
    m = re.search(r'\bunits?\s*(?:is|are|=|:)?\s*([^\s，。,；;、]{1,12})', sent, re.I)
    if m:
        tok = m.group(1).strip()
        if tok.lower() not in ('unit', 'units', 'unitless'):
            return tok
    return None


def _find_bounds(sent):
    # allow a few filler words between the keyword and the bracket:
    # "允许 [-50,80]"、"范围 [0,25]"、"allowed range [0, 100]"、"bounds: [0,100]"
    m = re.search(r'(?:允许|范围|区间|allowed|bounds?|limits?|range)'
                  r'[^\[\]\n]{0,16}?'
                  r'\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]', sent, re.I)
    if not m:
        return None
    lo, hi = float(m.group(1)), float(m.group(2))
    return [lo, hi] if lo <= hi else None


def _unit_tokens_in(sent, unit_values):
    """Which of the dictionary's unit tokens actually appear in this sentence."""
    return [u for u in unit_values if u and _tok(u).search(sent)]


def _conversion_for(sent, unit_values):
    """Map unit -> [a,b] only when the sentence states the transformation for it."""
    conv = {}
    hits = _unit_tokens_in(sent, unit_values)
    off = _CONV_HINT.search(sent)
    mul = _CONV_MULT.search(sent)
    ident = _IDENTITY_HINT.search(sent)
    for u in hits:
        # Find the clause that mentions this unit. Stop the window at a comma/semicolon so
        # one unit's rule does not leak into the next ("x 目标 C，K 减 273.15" would
        # otherwise give C the K offset too).
        m = _tok(u).search(sent)
        start = max(0, m.start() - 40)
        window = sent[start:m.start() + 80]
        clause = re.split(r'[，,；;]', window)[0] if re.search(r'[，,；;]', window) else window
        # keep the part of the clause that actually contains the unit token
        if _tok(u).search(clause) is None:
            clause = window
        o = _CONV_HINT.search(clause)
        if o:
            conv[u] = [1, -abs(float(o.group(1)))]
            continue
        k = _CONV_MULT.search(clause)
        if k:
            conv[u] = [float(k.group(1)), 0]
            continue
        if _IDENTITY_HINT.search(clause):
            conv[u] = [1, 0]
    if not conv:
        # sentence-level fallback, applied only when exactly one unit is named
        if len(hits) == 1 and off:
            conv[hits[0]] = [1, -abs(float(off.group(1)))]
        elif len(hits) == 1 and mul:
            conv[hits[0]] = [float(mul.group(1)), 0]
        elif len(hits) == 1 and ident:
            conv[hits[0]] = [1, 0]
    return conv


def detect_columns(header, rows, dictionary_text):
    """Return (unit_cols, id_col, label_cols, measure_cols).

    A table can carry more than one unit column (e.g. ``T_unit`` for temperatures and
    ``scale`` for a percentage yield). Treating the first unit column as *the* unit
    column silently applies K/C conversions to a yield in ``fraction``. So every
    unit-like column is collected, and each measurement is paired with the unit column
    its own dictionary sentence names.
    """
    unit_cols = [c for c in header if _UNIT_NAME.search(c)]
    id_col = next((c for c in header if _ID_NAME.search(c)), None)

    label_cols = set()
    for c in header:
        if c in unit_cols or c == id_col:
            continue
        j = header.index(c)
        vals = [str(r[j]).strip() for r in rows if str(r[j]).strip() != '']
        # A column the dictionary explicitly describes as a measurement ("val 为测量值",
        # "T_avg 为温度均值") stays a measurement even when every value is NA — an
        # all-missing column is a *data-quality finding*, not a reason to reclassify it
        # as a label. The declaration must use a measurement word; "panel 是字符串" or
        # "source 是原表行位置" do NOT make a column a measurement.
        measured_desc = re.search(
            r'(?:为|是)\s*(?:温度|浓度|测量|占比|收率|均值|标准差|数值|含量|速率|浓度值|读数)|'
            r'(?:is|are)\s+(?:the\s+)?(?:mean|measurement|value|concentration|share|yield|rate|reading)',
            dictionary_text or '', re.I)
        declared = bool(measured_desc) and bool(_tok(c).search(dictionary_text or '')) and \
            bool(re.search(re.escape(c) + r'[^。\n]{0,20}?(?:为|是|is|are)\s*'
                           r'(?:温度|浓度|测量|占比|收率|均值|标准差|数值|含量|速率|读数|'
                           r'the\s+)?(?:mean|measurement|value|concentration|share|yield|rate|reading|'
                           r'温度|浓度|测量|占比|收率|均值|标准差|数值|含量|速率|读数)',
                           dictionary_text or '', re.I))
        if not vals:
            if not declared:
                continue
            continue
        numeric = sum(1 for v in vals if _is_num(v))
        if declared and (numeric / len(vals)) >= 0.0:
            # the dictionary named it; only a clearly textual column is still a label
            if numeric / len(vals) < 0.5 and not re.search(r'[NA０-９\d]', ' '.join(vals[:3])):
                label_cols.add(c)
            continue
        if _LABEL_NAME.search(c) or (numeric / len(vals)) < 0.5:
            label_cols.add(c)

    measure_cols = [c for c in header
                    if c not in label_cols and c not in unit_cols and c != id_col]
    return unit_cols, id_col, label_cols, measure_cols


def _unit_col_for(col, context, header, unit_cols):
    """Pick the unit column that this measurement's dictionary sentence refers to."""
    if not unit_cols:
        return None
    mentioned = [u for u in unit_cols if _tok(u).search(context)]
    if len(mentioned) == 1:
        return mentioned[0]
    if len(mentioned) > 1:
        # prefer the one named closest to the column's own name in the text
        m = _tok(col).search(context)
        pos = m.start() if m else 0
        def dist(u):
            mm = _tok(u).search(context)
            return abs((mm.start() if mm else 0) - pos)
        return min(mentioned, key=dist)
    # 2 unit columns but the sentence names neither: if there are as many unit columns
    # as measurement columns the pairing is ambiguous, so leave it to the caller to flag.
    return None


def _is_num(v):
    """True if the cell parses as a number, tolerating a comma decimal separator.

    Dictionaries with ``decimal=","`` store values as ``33,3``; treating those as
    non-numeric would class the only real measurement column as a label.
    """
    s = str(v).strip().replace('\u2212', '-')
    if not s:
        return False
    for cand in (s, s.replace(',', '.')):
        try:
            float(cand)
            return True
        except (TypeError, ValueError):
            continue
    return False


def parse_dictionary_plan(dictionary_text, header, rows):
    """Build a plan dict from dictionary prose. Returns (plan|None, notes)."""
    notes = []
    sents = [s.strip() for s in _SENT_SPLIT.split(dictionary_text) if s.strip()]
    unit_cols, id_col, label_cols, measure_cols = detect_columns(header, rows, dictionary_text)

    def values_of(col):
        j = header.index(col)
        return sorted({str(r[j]).strip() for r in rows if str(r[j]).strip()})

    # each metric may pair with its own unit column; fall back to the only one when unambiguous
    default_unit_col = unit_cols[0] if len(unit_cols) == 1 else None

    metrics, measures = {}, []
    for col in measure_cols:
        hit_idx = [i for i, s in enumerate(sents) if _tok(col).search(s)]
        if not hit_idx:
            # no dictionary sentence -> still a measurement, but rules are undetermined
            uc = default_unit_col
            target = col
            units = {target: [1, 0]}
            metrics[col] = {'target': target, 'units': units, 'source': 'dictionary:unstated',
                            'missing': {t: ('blank' if not str(t).strip() else 'not_reported')
                                        for t in DEFAULT_MISSING}}
            measures.append({'value': col, 'metric': col,
                             **({'unit_col': uc} if uc else {'unit': target})})
            notes.append('%s: no dictionary sentence found; treated as unitless identity and flagged' % col)
            continue

        # Dictionaries are written in clauses: the column's sentence names the target and
        # bounds, while its unit conversions often live in the following sentences of the
        # same numbered rule (e.g. "A2. T_avg ... 目标 °C" then "K 的绝对温度减 273.15").
        # A conversion sentence can also sit *after* the next numbered rule (when one rule
        # block defines two columns and a shared conversion follows them both), so keep
        # extending past numbered headers until we have seen at least one conversion rule
        # or we exhaust the dictionary. Bounds still come from the column's own sentence.
        lo = min(hit_idx)
        hi = max(hit_idx)
        start = lo
        while start > 0 and not re.match(r'^\s*[A-Z]?\d+[.、)]', sents[start]):
            start -= 1
        end = hi + 1
        while end < len(sents):
            if re.match(r'^\s*[A-Z]?\d+[.、)]', sents[end]):
                # look ahead: a conversion sentence after this header belongs to the block
                probe = ' '.join(sents[start:end])
                if _conversion_for(probe, (values_of(default_unit_col) if default_unit_col else [])):
                    break
                # conversion not yet seen -> include this header's sentence and go on
                end += 1
                continue
            end += 1
        context = ' '.join(sents[start:end])

        unit_col = _unit_col_for(col, context, header, unit_cols) or default_unit_col
        unit_values = values_of(unit_col) if unit_col else []

        # Bounds and the target unit belong to the *sentence that names this column*.
        # A numbered rule block can describe several columns (T_avg then T_sd), so
        # taking bounds from the whole block would give T_sd the T_avg range.
        own = ' '.join(sents[i] for i in hit_idx)
        target = _find_target(own) or _find_target(context)
        bounds = _find_bounds(own) or _find_bounds(context)
        conv = _conversion_for(context, unit_values)

        cand = list(unit_values) if unit_col else []
        if target and target not in cand:
            cand.append(target)
        if not cand:
            # No unit column and the dictionary names no target unit: the metric is
            # unitless. Use a readable target that is NOT the column name (a target equal
            # to the column name makes the rule look like a real unit and hides the gap).
            cand = ['unitless']
            notes.append('%s: no unit column and no target unit in the dictionary; '
                         'treated as unitless and flagged' % col)
        target = target or cand[0]

        units = {}
        for u in cand:
            units[u] = conv.get(u, [1, 0])
        # The target unit must always map to itself: an offset that was inferred for the
        # target token belongs to the *other* unit's conversion, not to the target.
        units[target] = [1, 0]
        if target in conv and conv[target] != [1, 0]:
            # Only apply the offset to units the dictionary actually talks about in the same
            # context; a unit it never mentions must stay quarantined, not inherit the offset.
            for u in list(units):
                if u != target and units[u] == [1, 0] and _tok(u).search(context):
                    units[u] = conv[target]
            notes.append('%s: offset %s applies to non-target units only (target %s maps to itself)'
                         % (col, conv[target], target))

        # A unit the dictionary never states a conversion for is *removed* from the rule's
        # unit table, so the engine quarantines those cells as unknown_unit. Putting an
        # undeclared unit in with an identity conversion would silently accept a value the
        # work order says is not convertible (e.g. an °F reading in a K/°C column).
        unknown = [u for u in cand if u != target and u not in conv]
        for u in unknown:
            units.pop(u, None)

        # Interval quantities (sd, se, sem, range, difference) do not take an additive offset.
        # Detect them from the column name *or* its dictionary sentence ("标准差"/"standard
        # deviation"/"spread"/"range"): a column called `b` may be a standard deviation
        # without any sd token in its name.
        if (re.search(r'(?:^|[_\s])(sd|std|se|sem|range|diff|delta|iqr)(?:$|[_\s])', col, re.I)
                or re.search(r'标准差|标准误|极差|极距|跨度|相差|差值|偏差|standard deviation|std\.? dev|'
                             r'standard error|\bsem\b|\bspread\b|interquartile|\biqr\b', own, re.I)):
            for u in units:
                units[u] = [units[u][0], 0]
            notes.append('%s: interval quantity detected; additive offset removed (scale-only conversion)' % col)

        rule = {'target': target, 'units': units, 'source': 'dictionary:' + col,
                'missing': {t: ('blank' if not str(t).strip() else 'not_reported') for t in DEFAULT_MISSING}}
        if bounds:
            rule['bounds'] = bounds
        if unknown:
            rule['undetermined_units'] = unknown
        # Spelling variants of a declared unit ("ug/mL" vs "μg/mL", "mg/l" vs "mg/L")
        # are aliases, not unknown units — map them so valid readings are not quarantined.
        try:
            from unit_alias import aliases_for, observed_unit_values
            obs = observed_unit_values(rows, header, unit_col)
            al = aliases_for(list(units), obs, notes)
            if al:
                rule['aliases'] = al
        except Exception:  # noqa: BLE001
            pass

        # Long-table layout: one measurement column whose meaning varies with a companion
        # column ("printed 是汇总浓度或标准差", "mean 范围 [0,20]、SD 范围 [0,2]"). Two levels
        # with their own bounds imply two metrics sharing this column — emit both, each
        # with its own range, and have the measure read the level from that column.
        levels = re.findall(r'([A-Za-z_][A-Za-z0-9_]*)\s*范围内?\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*'
                            r'(-?\d+(?:\.\d+)?)\s*\]', context)
        metric_col_name = None
        if len(levels) >= 2:
            level_names = {lv[0] for lv in levels}
            for c in (header if header else []):
                if c == col or c == unit_col or c == id_col:
                    continue
                jj = header.index(c)
                vals = {str(row[jj]).strip() for row in rows if str(row[jj]).strip()}
                if vals and level_names <= vals:
                    metric_col_name = c
                    break
        if metric_col_name:
            for lv_name, lo, hi in levels:
                sub_rule = dict(rule)
                sub_rule['bounds'] = [float(lo), float(hi)]
                sub_rule['source'] = 'dictionary:' + col + ':' + lv_name
                metrics[lv_name] = sub_rule
            measures.append({'value': col, 'metric_col': metric_col_name,
                             **({'unit_col': unit_col} if unit_col else {'unit': target})})
            notes.append('%s: long-table layout via %s; metrics %s with per-level bounds'
                         % (col, metric_col_name, [lv[0] for lv in levels]))
            continue

        metrics[col] = rule
        measures.append({'value': col, 'metric': col,
                         **({'unit_col': unit_col} if unit_col else {'unit': target})})
        if not bounds:
            notes.append('%s: no explicit allowed range; range check skipped' % col)
        if unknown:
            notes.append('%s: conversion not stated for %s; those cells are quarantined as unknown_unit'
                         % (col, unknown))

    if not metrics:
        return None, notes + ['dictionary did not identify any measurement column']

    key = [id_col] if id_col else ([header[0]] if header else [])
    if not id_col:
        notes.append('no id column declared; using %s as record key (confirm against the work order)' % (key[0] if key else 'n/a'))

    plan = {'source': 'dictionary-derived', 'key': key, 'measures': measures,
            'metrics': metrics, 'unit_cols': unit_cols, 'id_col': id_col,
            'label_cols': sorted(label_cols), 'notes': notes,
            'missing': {t: 'not_reported' for t in DEFAULT_MISSING}}
    if id_col:
        # the engine takes the rid column from plan['id']
        plan['id'] = id_col
    # NOTE: deliberately no 'records' key. ledger.collect() prefers an inline
    # 'records' table over 'file'; an empty list there would silently read zero rows.
    return plan, notes


def _plan_from_json_dict(dj, header, rows, notes):
    """JSON dictionaries (dialect/key/fields/rules) -> plan.

    The dictionary's ``fields`` text tells what each column *is*. A percentage
    metric is written as "公布占比"; its numerator/denominator ("分子"/"分母") are
    supporting counts, not separate measurements, so they must not become metrics.
    """
    unit_cols, id_col, label_cols, measure_cols = detect_columns(header, rows, json.dumps(dj))
    unit_col = unit_cols[0] if unit_cols else None
    fields = dj.get('fields') or {}
    rules = dj.get('rules') or {}

    def role_of(col):
        desc = str(fields.get(col, ''))
        if re.search(r'分子|numerator', desc, re.I):
            return 'numerator'
        if re.search(r'分母|denominator', desc, re.I):
            return 'denominator'
        if re.search(r'占比|比例|百分比|share|rate|percent', desc, re.I):
            return 'rate'
        if re.search(r'标度|scale', desc, re.I):
            return 'scale'
        if re.search(r'标识|定位|ref|证据', desc, re.I):
            return 'ref'
        return 'value'

    roles = {c: role_of(c) for c in header}
    # a column is a metric if it is a measurement column and not a numerator/denominator/scale/ref
    measure_cols = [c for c in measure_cols if roles.get(c) not in ('numerator', 'denominator', 'scale', 'ref')]
    # if the ONLY numeric-looking column left is the rate, keep it; otherwise keep all non-support columns
    rate_cols = [c for c in measure_cols if roles.get(c) == 'rate']

    to_pct = rules.get('to_percent') or {}
    d = dj.get('dialect') or {}
    b = rules.get('bounds')
    metrics, measures = {}, []
    for col in measure_cols:
        if to_pct:
            units = {k: [float(v), 0] for k, v in to_pct.items()}
            target = next(iter(units))
            units.setdefault(target, [1, 0])
        else:
            units = {col: [1, 0]}
            target = col
        rule = {'target': target, 'units': units, 'source': 'dictionary:' + col,
                'missing': {t: ('blank' if not str(t).strip() else 'not_reported') for t in DEFAULT_MISSING}}
        # the engine reads the decimal separator per metric rule, not from the plan top level
        if d.get('decimal'):
            rule['decimal'] = d['decimal']
        if isinstance(b, list) and len(b) == 2:
            rule['bounds'] = [float(b[0]), float(b[1])]
        tol = rules.get('tolerance_percentage_points')
        num_col = next((c for c in header if roles.get(c) == 'numerator'), None)
        den_col = next((c for c in header if roles.get(c) == 'denominator'), None)
        if tol is not None and num_col and den_col:
            rule['ratio'] = {'numerator': num_col, 'denominator': den_col,
                             'scale': 100, 'tolerance': str(tol), 'keep_unverified': True}
        metrics[col] = rule
        measures.append({'value': col, 'metric': col,
                         **({'unit_col': unit_col} if unit_col else {'unit': target})})
        if num_col or den_col:
            notes.append('%s: numerator/denominator columns (%s/%s) are supporting counts, not metrics'
                         % (col, num_col, den_col))

    d = dj.get('dialect') or {}
    # The dictionary's declared key is authoritative for record identity: it names a
    # column (e.g. "cell") that is a business key, not a label, even though its values
    # are strings. Using "ref" (the source locator) as the id would rename every record.
    declared_key = dj.get('key')
    key = declared_key or ([id_col] if id_col else header[:1])
    plan = {'source': 'dictionary-json', 'key': list(key), 'measures': measures,
            'metrics': metrics, 'unit_cols': unit_cols, 'id_col': id_col,
            'label_cols': sorted(label_cols),
            'delimiter': d.get('delimiter'), 'decimal': d.get('decimal'),
            'encoding': d.get('encoding')}
    if declared_key and len(declared_key) == 1:
        # The engine's rid column is plan['id']. A declared key is a business key, so use
        # it as the record identity too (otherwise rid falls back to the row number and
        # 'ref' - the source locator - would be picked instead).
        plan['id'] = declared_key[0]
        plan['id_col'] = declared_key[0]
    if not metrics:
        return None, notes + ['JSON dictionary did not identify any measurement column']
    return plan, notes


def plan_from_case_files(case, base_dir):
    """Build a plan from the case's own data + dictionary. Returns (plan|None, notes)."""
    notes = []
    data_name = case.get('data') or case.get('dataset') or case.get('table')
    if not data_name:
        nested = case.get('dataset') or {}
        if isinstance(nested, dict):
            data_name = nested.get('data') or nested.get('path')
    if not data_name:
        return None, ['case has no data file reference']

    # Locate the dictionary FIRST: a JSON dictionary declares its dialect (e.g. a
    # semicolon delimiter and comma decimal), and we must read the table the same way
    # or the very first row fails with "bad width".
    dict_path = None
    for key_name in ('dictionary', 'dictionaries', 'workorder', 'work_order'):
        v = case.get(key_name)
        if isinstance(v, str):
            dict_path = v
            break
        if isinstance(v, list) and v and isinstance(v[0], str):
            dict_path = v[0]
            break
    if dict_path is None:
        for name in ('dictionary.md', 'dictionary.json', 'workorder.md', 'work_order.md', 'dictionary.txt'):
            if os.path.exists(os.path.join(base_dir, name)):
                dict_path = name
                break
    if not dict_path:
        return None, ['no dictionary file found; cannot derive per-field rules']

    path = dict_path if os.path.isabs(dict_path) else os.path.join(base_dir, dict_path)
    if not os.path.exists(path):
        return None, ['dictionary file not found: %s' % dict_path]

    text = _read_text(path)
    ext = os.path.splitext(path)[1].lower()

    # dialect from the dictionary (JSON) or from the data file's own extension
    prog = {'encoding': 'utf-8-sig',
            'delimiter': '\t' if str(data_name).lower().endswith('.tsv') else ','}
    dict_says_delim = False
    if ext == '.json':
        try:
            dj = json.loads(text)
        except Exception:  # noqa: BLE001
            return None, ['dictionary JSON unparsable']
        d = dj.get('dialect') or {}
        if d.get('delimiter'):
            prog['delimiter'] = d['delimiter']
            dict_says_delim = True
        if d.get('encoding'):
            prog['encoding'] = 'utf-8-sig' if str(d['encoding']).lower() in ('utf-8', 'utf8') else d['encoding']

    # Chinese lab exports are often GBK/GB18030; reading them as utf-8 raises on the
    # first non-UTF-8 byte and the whole case dies. Sniff a working encoding first.
    try:
        from encoding_detect import sniff_encoding
        dpath_enc = data_name if os.path.isabs(data_name) else os.path.join(base_dir, data_name)
        enc, enc_ok = sniff_encoding(dpath_enc)
        if enc_ok and enc and prog.get('encoding') in (None, 'utf-8-sig', 'utf-8'):
            prog['encoding'] = enc
            if enc not in ('utf-8-sig', 'utf-8'):
                notes.append('table encoding sniffed as %s' % enc)
    except Exception:  # noqa: BLE001
        pass

    # A markdown dictionary usually states no dialect, so sniff the delimiter from the
    # table itself: a semicolon- or tab-separated file read as comma becomes one giant
    # column and the dictionary then matches no measurement column at all.
    if not dict_says_delim:
        try:
            dpath0 = data_name if os.path.isabs(data_name) else os.path.join(base_dir, data_name)
            sample = open(dpath0, encoding=prog.get('encoding', 'utf-8-sig'), errors='replace').read(4096)
            cand = {}
            for sep in (',', ';', '\t'):
                first = sample.splitlines()[0] if sample.splitlines() else ''
                cand[sep] = first.count(sep)
            best = max(cand, key=lambda s: cand[s])
            if cand[best] > 0:
                prog['delimiter'] = best
        except Exception:  # noqa: BLE001
            pass

    try:
        from pathlib import Path as _Path
        from ledger import rows as _rows
        dpath = data_name if os.path.isabs(data_name) else os.path.join(base_dir, data_name)
        db_table = None
        _db_rows = None
        if str(dpath).lower().endswith(('.db', '.sqlite', '.sqlite3')):
            # The task lists 数据库字段 among what the deliverable covers: a case may hand
            # over a SQLite file instead of a CSV. Read the chosen table as a table.
            from db_input import read_table as _db_read, schema_summary as _db_schema
            hdr, body_rows, db_table = _db_read(dpath, case.get('db_table') or case.get('table_name'))
            notes.append('database input: table %r (%d columns, %d rows)'
                         % (db_table, len(hdr), len(body_rows)))
            try:
                sch = _db_schema(dpath, db_table)
                notes.append('database schema: %s' % [(c['name'], c['type'], c['pk'])
                                                      for c in sch.get('columns', [])])
            except Exception:  # noqa: BLE001
                pass
            recs = [dict(zip(hdr, r)) for r in body_rows]
            prog['db_table'] = db_table
            # ledger.collect reads plan['records'] when present; a .db file cannot be
            # re-read by the CSV loader, so carry the rows inline.
            _db_rows = [dict(zip(hdr, r)) for r in body_rows]
        else:
            recs = list(_rows(_Path(dpath), prog))
        if not recs:
            return None, ['data table is empty']
        # Headers often carry padding ("a , val ") in exported spreadsheets. Left as-is
        # they never match the dictionary's column name and the metric silently gets no
        # rule at all, so strip the header here and note that we did. The body must be
        # read with the *same* stripped names — reading it with the raw ones raises a
        # KeyError on the padded column.
        raw_header = list(recs[0].keys())
        header = [h.strip() for h in raw_header]
        if header != raw_header:
            notes.append('stripped surrounding whitespace from %d column header(s)'
                         % sum(1 for a, b in zip(raw_header, header) if a != b))
        body = []
        for r in recs:
            body.append([r.get(h, '') for h in raw_header])
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if 'Bad header' in msg or 'duplicate' in msg.lower():
            return None, ['data table header is unusable (%s); need unique, non-blank column '
                          'names or a case adapter' % msg]
        return None, ['could not read data table for inference: %s' % exc]

    if ext == '.json':
        plan, more = _plan_from_json_dict(dj, header, body, notes)
    else:
        plan, more = parse_dictionary_plan(text, header, body)
        notes.extend(more)
    if plan is None:
        return None, notes
    # A reported-ratio audit is stated in prose ("比较 |公布百分数 − 100×hits/total| 与…容差")
    # while the numeric tolerance often sits in a companion dictionary. Attach it to the
    # percentage-like metric when both the formula and the tolerance can be read.
    try:
        from ratio_from_case import apply_ratio_to_plan
        task_text_r = ''
        for name in ('task.md', 'task.txt', 'workorder.md'):
            p = os.path.join(base_dir, name)
            if os.path.exists(p):
                task_text_r = _read_text(p)
                break
        apply_ratio_to_plan(plan, [text, task_text_r], header, notes)
    except Exception as exc:  # noqa: BLE001
        notes.append('ratio inference skipped: %s' % exc)
    # Cross-table primary-key alignment: the engine supports joins, but a dictionary-
    # derived plan never had any, so a case whose site/edition lookup tables live next
    # to the data would silently drop them. The work order states these rules in prose.
    try:
        from join_from_case import infer_joins
        task_text = ''
        for name in ('task.md', 'task.txt', 'workorder.md'):
            p = os.path.join(base_dir, name)
            if os.path.exists(p):
                task_text = _read_text(p)
                break
        joins = infer_joins(text, task_text, header, base_dir, notes)
        if joins:
            plan['joins'] = joins
            # A join target whose name says 'priority' is the ranking column the engine
            # reads from plan['priority'] (same column name as the join's 'as').
            for j in joins:
                if re.search(r'priority|优先级', j.get('as', ''), re.I):
                    plan.setdefault('priority', j['as'])
                    break
            # "业务键 (site_id,period,stat)" / "business key (...)" names the comparison key.
            m = re.search(r'(?:业务键|business key|primary key)\s*[（(]([^）)]+)[）)]', task_text + text)
            if m:
                cols = [c.strip() for c in m.group(1).split(',') if c.strip()]
                if cols and all(c in header or any(j['as'] == c for j in joins) for c in cols):
                    plan['key'] = cols
            # "低优先级有效数可独立入选" authorises adjudicating on eligible rows only;
            # without it the engine conservatively defers any group containing an
            # invalid row (and would keep far more cells than the work order allows).
            if re.search(r'有效候选|有效数可独立入选|eligible[ -]?only|仅对有效', task_text + text, re.I):
                plan['eligible_only'] = True
    except Exception as exc:  # noqa: BLE001
        notes.append('join inference skipped: %s' % exc)
    # The engine re-reads the table from `plan['file']`, so the dialect we sniffed to
    # build the plan must travel with it — otherwise a semicolon/tab table is read back
    # as one comma-joined column and every lookup fails with KeyError.
    plan.setdefault('delimiter', prog.get('delimiter'))
    if prog.get('encoding'):
        plan.setdefault('encoding', prog['encoding'])
    # If the header needed stripping, remember the raw->clean mapping so the engine can
    # rename columns exactly the way the inference saw them.
    if header != raw_header:
        plan.setdefault('header_cleanup', dict(zip(raw_header, header)))
    # A database input cannot be re-read by the CSV loader: hand the rows over inline.
    if _db_rows:
        plan.setdefault('records', _db_rows)
    return plan, notes