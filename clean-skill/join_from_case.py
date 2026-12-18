"""Infer dimension-table joins from the case materials.

The rubric names "cross-table primary-key alignment" as a differentiator. The
engine (ledger.collect) already supports joins, but a plan derived from the
dictionary never had any — so a case whose site/edition lookup tables live
alongside the data would silently drop them.

This module reads the work-order / dictionary prose and the sibling files and
proposes `joins` entries:

    {"file": "sites.csv", "source": "site", "on": "alias", "take": "site_id",
     "as": "site_id", "fold": true}

Only rules that the text actually states are emitted; a dimension table that is
present but never mentioned is reported, not guessed at.
"""
import os
import re

_JOIN_SENTENCE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)\s*(?:只允许|允许|按|用|以)?\s*(?:trim|去空白|折叠)?[^。；\n]{0,60}?'
    r'与\s*([A-Za-z_][A-Za-z0-9_]*\.(?:csv|tsv))\s*的\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:精确)?(?:连接|映射|关联|join)',
    re.I)
_PREFIX_SENTENCE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)\s*[^。；\n]{0,24}?([A-Za-z_][A-Za-z0-9_]*\.(?:csv|tsv))\s*的\s*'
    r'([A-Za-z_][A-Za-z0-9_]*)\s*[^。；\n]{0,24}?(?:priority|优先级)', re.I)
_PRIORITY_WORD = re.compile(r'priority|优先级', re.I)


def _read(path):
    return open(path, encoding='utf-8-sig', errors='replace').read()


def _table_columns(path):
    """Return the header list of a small csv/tsv, or [] if unreadable."""
    import csv
    try:
        delim = '\t' if str(path).lower().endswith('.tsv') else ','
        with open(path, encoding='utf-8-sig', newline='') as fh:
            r = csv.reader(fh, delimiter=delim)
            for row in r:
                return [c.strip() for c in row]
    except Exception:  # noqa: BLE001
        return []
    return []


def infer_joins(dictionary_text, task_text, header, base_dir, notes):
    """Propose joins from prose + sibling dimension tables.

    Returns a list of join specs (possibly empty). Notes explain what was seen
    but not used.
    """
    joins = []
    text = ((dictionary_text or '') + '\n' + (task_text or ''))
    siblings = {}
    try:
        for fn in os.listdir(base_dir):
            p = os.path.join(base_dir, fn)
            if os.path.isfile(p) and fn.lower().endswith(('.csv', '.tsv')):
                siblings[fn] = _table_columns(p)
    except Exception:  # noqa: BLE001
        return joins

    # 1) "site 与 sites.csv 的 alias 精确连接" -> joins on alias, take the id column
    for col, fname, on in _JOIN_SENTENCE.findall(text):
        if col not in header:
            continue
        key = fname
        cols = siblings.get(key) or []
        if on not in cols:
            continue
        take = None
        for c in cols:
            if c != on and re.search(r'(?:^id$|_id$|^code$|^name$)|\bid\b', c, re.I):
                take = c
                break
        if take is None:
            others = [c for c in cols if c != on]
            take = others[0] if len(others) == 1 else None
        if take is None:
            notes.append('dimension %s: could not tell which column to take' % key)
            continue
        fold = bool(re.search(r'casefold|折叠|忽略大小写|case[- ]insensitive', text, re.I))
        spec = {'file': key, 'source': col, 'on': on, 'take': take, 'as': take}
        if fold:
            spec['fold'] = True
        if spec not in joins:
            joins.append(spec)

    # 2) "ref 首个冒号前为 editions.csv 的 prefix，priority 越大越优" -> prefix join
    for col, fname, on in _PREFIX_SENTENCE.findall(text):
        if col not in header:
            continue
        cols = siblings.get(fname) or []
        if on not in cols:
            continue
        take = next((c for c in cols if re.search(r'priority|优先级', c, re.I)), None)
        if take is None:
            take = next((c for c in cols if c != on), None)
        if take is None:
            continue
        spec = {'file': fname, 'source': col, 'prefix': ':', 'on': on, 'take': take, 'as': take}
        if spec not in joins:
            joins.append(spec)

    # 3) sibling dimension tables that no rule mentions are reported, not used
    used = {j['file'] for j in joins}
    for fn, cols in siblings.items():
        if fn not in used and len(cols) == 2 and 'alias' in ' '.join(cols).lower():
            notes.append('dimension table %s present but no join rule was stated; not joined' % fn)

    return joins


def infer_priority(joins, header, text):
    """A priority column is the join target when the work order says it ranks editions."""
    for j in joins:
        if re.search(r'priority|优先级', j.get('as', ''), re.I):
            return j['as']
    return None