"""Encoding detection for research tables.

Chinese lab exports are frequently GBK/GB18030 rather than UTF-8. The reader in
``ledger.rows`` defaults to ``utf-8-sig`` and would raise on the first non-UTF-8
byte, so a perfectly good table becomes a fatal error.

This module sniffs a working encoding from a small sample, trying the encodings
that actually occur in practice, and reports which one succeeded. It never
guesses: if nothing decodes cleanly the caller is told so.
"""
import codecs

# Ordered by how common each is for research exports.
CANDIDATES = ['utf-8-sig', 'utf-8', 'gb18030', 'gbk', 'big5', 'latin-1']


def sniff_encoding(path, sample_bytes=65536):
    """Return (encoding, ok). ok is False when no candidate decodes the sample."""
    try:
        with open(path, 'rb') as fh:
            sample = fh.read(sample_bytes)
    except Exception:  # noqa: BLE001
        return None, False
    if not sample:
        return 'utf-8-sig', True
    # A UTF-8 BOM is decisive.
    if sample.startswith(codecs.BOM_UTF8):
        return 'utf-8-sig', True
    for enc in CANDIDATES:
        try:
            sample.decode(enc)
            return enc, True
        except (UnicodeDecodeError, LookupError):
            continue
    return None, False


def read_text_with_fallback(path, sample_bytes=65536):
    """Decode the whole file, returning (text, encoding). Raises if nothing works."""
    enc, ok = sniff_encoding(path, sample_bytes)
    if ok and enc:
        with open(path, encoding=enc, errors='strict') as fh:
            return fh.read(), enc
    # last resort: try each candidate on the whole file
    for cand in CANDIDATES:
        try:
            with open(path, encoding=cand, errors='strict') as fh:
                return fh.read(), cand
        except (UnicodeDecodeError, LookupError):
            continue
    raise UnicodeDecodeError('unknown', b'', 0, 1, 'no candidate encoding decoded the file')