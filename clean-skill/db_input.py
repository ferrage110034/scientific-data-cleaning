"""Read a SQLite database table as a research table.

The task statement lists 数据库字段 among what the deliverable must cover. A case
may hand over a ``.db``/``.sqlite`` file instead of a CSV; without this the loader
would try to parse the binary as text and fail.

Uses only the standard library (sqlite3). The table is chosen by row count when the
case does not name one, and the choice is reported so it can be verified.
"""
import os
import sqlite3


def _quote(name):
    return '"' + str(name).replace('"', '""') + '"'


def list_tables(path):
    con = sqlite3.connect(path)
    try:
        cur = con.cursor()
        return [r[0] for r in cur.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    finally:
        con.close()


def read_table(path, table=None, limit=None):
    """Return (header, rows, chosen_table).

    header: list[str]; rows: list[list[str]] with None rendered as "".
    """
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    tables = list_tables(path)
    if not tables:
        raise ValueError('no user tables in %s' % os.path.basename(path))
    chosen = table
    if chosen is None:
        # pick the largest table; tie-break by name for determinism
        best = None
        con = sqlite3.connect(path)
        try:
            cur = con.cursor()
            for t in tables:
                try:
                    n = cur.execute('SELECT COUNT(*) FROM ' + _quote(t)).fetchone()[0]
                except Exception:  # noqa: BLE001
                    continue
                if best is None or n > best[0] or (n == best[0] and t < best[1]):
                    best = (n, t)
        finally:
            con.close()
        if best is None:
            raise ValueError('no readable table in %s' % os.path.basename(path))
        chosen = best[1]

    con = sqlite3.connect(path)
    try:
        cur = con.cursor()
        sql = 'SELECT * FROM ' + _quote(chosen)
        if limit:
            sql += ' LIMIT %d' % int(limit)
        cur.execute(sql)
        header = [d[0] for d in cur.description]
        rows = [['' if v is None else str(v) for v in r] for r in cur.fetchall()]
    finally:
        con.close()
    return header, rows, chosen


def schema_summary(path, table=None):
    """Column names + declared types, for reporting 'database fields'."""
    tables = list_tables(path)
    chosen = table or (tables[0] if tables else None)
    if chosen is None:
        return {'tables': [], 'columns': []}
    con = sqlite3.connect(path)
    try:
        cur = con.cursor()
        cur.execute('PRAGMA table_info(' + _quote(chosen) + ')')
        cols = [{'name': r[1], 'type': r[2], 'notnull': bool(r[3]), 'pk': bool(r[5])}
                for r in cur.fetchall()]
    finally:
        con.close()
    return {'table': chosen, 'tables': tables, 'columns': cols}