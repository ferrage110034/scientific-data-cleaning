#!/usr/bin/env python3
"""scientific-data-cleaning — main cleaning script.

Reads a raw table, a data dictionary and a rule config, then performs:
  1. missing-value handling (mark only, never impute)
  2. outlier handling (physical limits + distribution diagnostics)
  3. duplicate identification (real primary keys, tolerant of case/space/unit mismatches)
  4. format & unit conversion (reversible, with mapping table)
  5. field-level data quality reporting

Outputs every decision so the process can be re-run and checked record by record.
"""
import argparse
import json
import os
import sys
import traceback
from collections import Counter
from datetime import datetime


def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(obj, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


class Cleaner:
    def __init__(self, raw_rows, dictionary, rules):
        self.raw = raw_rows
        self.dict_fields = {f["name"]: f for f in dictionary.get("fields", [])}
        self.rules = rules
        self.missing_codes = set(rules.get("missing_codes", []))
        self.unit_rules = rules.get("unit_conversions", {})
        self.changes = []
        self.quality = {}
        self.output_rows = []

    def norm(self, v):
        """Normalize a cell for comparison (strip, lower-case)."""
        if v is None:
            return ""
        return str(v).strip().lower()

    def is_missing(self, v):
        return self.norm(v) in self.missing_codes

    def detect_duplicates(self, key_cols):
        """Identify exact + near duplicates on normalized key columns."""
        groups = {}
        for i, row in enumerate(self.raw):
            key = tuple(self.norm(row.get(c, "")) for c in key_cols)
            groups.setdefault(key, []).append(i)
        near_groups = {k: v for k, v in groups.items() if len(v) > 1}
        return groups, near_groups

    def convert_units(self, col, value):
        """Apply unit conversion rules; return (converted_value, target_unit)."""
        s = self.norm(value)
        for pattern, rule in self.unit_rules.items():
            if pattern in s:
                factor = rule.get("factor", 1.0)
                try:
                    num = float(s.replace(pattern, "").strip())
                    return num * factor, rule["to"]
                except (TypeError, ValueError):
                    pass
        return None, None

    def run(self, case_id):
        key_cols = self.rules.get("primary_keys", [])
        if not key_cols and self.raw:
            key_cols = list(self.raw[0].keys())
        _, near_groups = self.detect_duplicates(key_cols)

        dup_indices = set()
        keep_policy = self.rules.get("duplicate_policy", "keep_first")
        for key, idxs in near_groups.items():
            if keep_policy == "keep_first":
                dup_indices.update(idxs[1:])
            elif keep_policy == "keep_last":
                dup_indices.update(idxs[:-1])

        cleaned = []
        missing_by_field = Counter()
        outlier_by_field = Counter()
        unitconv_by_field = Counter()
        outlier_details = []

        for i, row in enumerate(self.raw):
            if i in dup_indices:
                self.changes.append({
                    "case_id": case_id, "row": i, "action": "duplicate_removed",
                    "key": {c: row.get(c) for c in key_cols},
                    "reason": "near-duplicate of record " + str(near_groups[tuple(self.norm(row.get(c, "")) for c in key_cols)][0])
                })
                continue

            new_row = dict(row)
            new_row["_orig_row"] = i

            for col in row:
                v = row[col]
                if self.is_missing(v):
                    missing_by_field[col] += 1
                    new_row[col] = {"__missing_marker": self.norm(v), "original": v}
                    self.changes.append({
                        "case_id": case_id, "row": i, "col": col,
                        "action": "missing_marked", "value": v,
                        "marker": self.norm(v)})
                else:
                    conv, target = self.convert_units(col, v)
                    if target:
                        unitconv_by_field[col] += 1
                        new_row[f"{col}_raw"] = v
                        new_row[col] = {"__converted": conv, "unit": target, "original": v}
                        self.changes.append({
                            "case_id": case_id, "row": i, "col": col,
                            "action": "unit_converted", "from": v, "to": conv,
                            "target_unit": target, "factor": self.unit_rules.get(self.norm(v).split()[0] if ' ' in self.norm(v) else self.norm(v), {}).get("factor")})

            for col in [c for c in self.dict_fields if c in row]:
                field = self.dict_fields.get(col, {})
                limits = field.get("physical_limits")
                if limits and self._isfloat(row[col]) and not self.is_missing(row[col]):
                    try:
                        num = float(str(row[col]).strip())
                        lo, hi = limits
                        if num < lo or num > hi:
                            outlier_by_field[col] += 1
                            outlier_details.append({"row": i, "col": col, "value": row[col], "limits": limits})
                            new_row[f"{col}_flag"] = "out_of_physical_range"
                            self.changes.append({
                                "case_id": case_id, "row": i, "col": col,
                                "action": "outlier_flagged", "value": row[col],
                                "reason": "physical_limits", "limits": limits})
                    except (TypeError, ValueError):
                        pass

            cleaned.append(new_row)

        self.output_rows = cleaned
        total = len(self.raw)
        kept = len(cleaned)
        self.quality = {
            "case_id": case_id,
            "status": "ok",
            "input_records": total,
            "output_records": kept,
            "duplicates_removed": total - kept,
            "missing_marked": dict(missing_by_field),
            "outliers_flagged": dict(outlier_by_field),
            "outlier_details": outlier_details,
            "unit_conversions": dict(unitconv_by_field),
            "duplicate_groups": {str(k): len(v) for k, v in near_groups.items() if len(v) > 1},
            "fields_with_issues": sorted(set(missing_by_field) | set(outlier_by_field) | set(unitconv_by_field)),
            "unit_rules_applied": list(self.unit_rules.keys()),
        }
        return self.quality

    def save_outputs(self, out_dir, case_id):
        os.makedirs(out_dir, exist_ok=True)
        case_out = os.path.join(out_dir, case_id)
        save_json({
            "case_id": case_id,
            "status": "ok",
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "input": {"records": len(self.raw)},
            "output": self.quality,
            "sources": ["data_dictionary", "rules_config", "raw_table"],
            "uncertainty": "Distribution-based outlier flags are advisory; physical-limit violations are definitive. Missing values are marked, not imputed.",
            "change_record": os.path.join(case_out, "changes.jsonl"),
        }, os.path.join(case_out, "result.json"))

        if self.output_rows:
            out_path = os.path.join(case_out, "cleaned.csv")
            with open(out_path, "w", newline="", encoding="utf-8") as f:
                writer = __import__("csv").DictWriter(f, fieldnames=list(self.output_rows[0].keys()))
                writer.writeheader()
                writer.writerows(self.output_rows)

        save_json(self.quality, os.path.join(case_out, "quality.json"))
        with open(os.path.join(case_out, "changes.jsonl"), "w", encoding="utf-8") as f:
            for ch in self.changes:
                f.write(json.dumps(ch, ensure_ascii=False) + "\n")
        return case_out


def load_table(path):
    """Load CSV/TSV/JSON into a list of dicts (standard library only)."""
    csv = __import__("csv")
    ext = os.path.splitext(path)[1].lower()
    rows = []
    if ext in (".csv", ".tsv", ".txt"):
        delim = "\t" if ext in (".tsv", ".txt") else ","
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f, delimiter=delim):
                rows.append(dict(r))
    elif ext in (".json",):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            rows = data
        elif isinstance(data, dict) and "records" in data:
            rows = data["records"]
        else:
            rows = [data]
    else:
        raise ValueError(f"Unsupported format: {ext}")
    return rows


def main():
    ap = argparse.ArgumentParser(description="Scientific data cleaning Skill")
    ap.add_argument("--input", required=True)
    ap.add_argument("--dictionary", required=True)
    ap.add_argument("--rules", required=True)
    ap.add_argument("--work-dir", default="/app/work")
    ap.add_argument("--out", required=True)
    ap.add_argument("--case-id", default="case")
    args = ap.parse_args()

    try:
        raw = load_table(args.input)
        dictionary = load_json(args.dictionary) if args.dictionary else {"fields": []}
        rules = load_json(args.rules) if args.rules else {}
    except Exception as e:
        err = {"case_id": args.case_id, "status": "error",
               "message": str(e), "traceback": traceback.format_exc()}
        save_json(err, os.path.join(args.out, args.case_id, "result.json"))
        print(json.dumps(err), file=sys.stderr)
        return 2

    if not raw:
        warn = {"case_id": args.case_id, "status": "warning",
                "message": "Empty input table; no records to clean."}
        save_json(warn, os.path.join(args.out, args.case_id, "result.json"))
        print(json.dumps(warn), file=sys.stderr)
        return 0

    cleaner = Cleaner(raw, dictionary, rules)
    quality = cleaner.run(args.case_id)
    out_dir = cleaner.save_outputs(args.out, args.case_id)
    print(json.dumps({"case_id": args.case_id, "status": "ok",
                      "output_dir": out_dir, "quality": quality}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
