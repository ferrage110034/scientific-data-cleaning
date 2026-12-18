"""Unit-spelling aliases: map data spellings onto the units the dictionary declares.

A dictionary often writes a unit one way (``μg/mL``) while the exported table uses
another (``ug/mL``, ``µg/ml``, ``UG/ML``). The engine quarantines any unit token
that is not a key of the metric's ``units`` table — so a purely cosmetic difference
would throw away valid readings as ``unknown_unit``.

This module proposes ``aliases`` entries only for spellings that normalise to the
same unit under a conservative rule (casefold + NFKC + greek-mu -> ascii-u). It
never maps two *different* physical units together.
"""
import re
import unicodedata

_MU = {'\u03bc': 'u', '\u00b5': 'u'}  # greek small mu, micro sign


def _norm(unit):
    """Normalise a unit token for comparison only (never for display)."""
    s = unicodedata.normalize('NFKC', str(unit).strip())
    s = ''.join(_MU.get(ch, ch) for ch in s)
    s = re.sub(r'\s+', '', s)
    return s.casefold()


def aliases_for(declared_units, observed_units, notes):
    """Return {observed: declared} for spellings that normalise to a declared unit."""
    aliases = {}
    declared = list(declared_units or [])
    by_norm = {}
    for u in declared:
        by_norm.setdefault(_norm(u), u)
    for obs in observed_units or []:
        if obs in declared or not str(obs).strip():
            continue
        n = _norm(obs)
        target = by_norm.get(n)
        if target and target != obs:
            aliases[obs] = target
        else:
            # case-only differences (e.g. "mg/l" vs "mg/L") are still the same unit
            for u in declared:
                if _norm(u) == n and u != obs:
                    aliases[obs] = u
                    break
    if aliases:
        notes.append('unit aliases inferred from spelling variants: %s' % aliases)
    return aliases


def observed_unit_values(rows, header, unit_col):
    """Distinct non-blank unit tokens actually present in the table."""
    if not unit_col or unit_col not in header:
        return []
    j = header.index(unit_col)
    out = set()
    for r in rows:
        try:
            v = str(r[j]).strip()
        except Exception:  # noqa: BLE001
            continue
        if v:
            out.add(v)
    return sorted(out)