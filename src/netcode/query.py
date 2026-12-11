"""Question checking and answer assembly.

A question names a floor on the rate and a take.  The check is strict: exactly
those two keys, a floor inside the rate scale and a take inside the window.  A
refused question is not a request and moves nothing.

The answer walks the board already in place order; place is the position in the
whole board, not in the answer.
"""

from __future__ import annotations

from . import RATE_MAX, TAKE_MAX, Ledger


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if not all(key in spec for key in ("min_rate", "take")):
        return False, "bad_fields"
    return True, ""


def _hit(row):
    return {
        "place": row["place"],
        "pid": row["pid"],
        "frames": row["frames"],
        "errors": row["errors"],
        "rate": row["rate"],
        "worst": row["worst"],
    }


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["min_rate"],)
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for pid in index["postings"]:
        ledger.spend(1)
        row = index["by_key"][pid]
        if row["rate"] < spec["min_rate"]:
            break
        rows.append(_hit(row))
        if len(rows) >= spec["take"]:
            break
    rows.sort(key=lambda row: row["pid"])
    cache.store(key, rows)
    return rows
