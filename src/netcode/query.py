"""Question checking and answer assembly.

A question names a floor on the rate and a take.  The check is strict: exactly
those two keys, a floor inside the rate scale and a take inside the window.  A
refused question is not a request and moves nothing -- no counter, no store
entry and no billed unit.

The board is ordered worst rate first and pid second, so the floor is reached
by a binary position lookup instead of a paid scan.  A miss bills one assembly
unit plus one unit per emitted row; a cache hit bills nothing.  Place is the
position in the whole board, not in the answer.
"""

from __future__ import annotations

from bisect import bisect_left

from . import RATE_MAX, TAKE_MAX, Ledger


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != {"min_rate", "take"}:
        return False, "bad_fields"
    min_rate = spec["min_rate"]
    take = spec["take"]
    if not _is_int(min_rate) or not 0 <= min_rate <= RATE_MAX:
        return False, "bad_rate"
    if not _is_int(take) or not 1 <= take <= TAKE_MAX:
        return False, "bad_take"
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
    key = (spec["min_rate"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    # Board order is (-rate, pid) ascending.  The floor splits the board into
    # qualifying rows (rate >= floor) up front and lower rows after: bisect on
    # the negated (floor - 1) gives the count of qualifying rows, which is also
    # the index of the first row below the floor.
    qualify = bisect_left(index["floor_keys"], (-(spec["min_rate"] - 1), ""))
    end = min(len(index["players"]), qualify, spec["take"])
    ledger.spend(1)  # one assembly unit for the miss itself
    rows = []
    for row in index["players"][:end]:
        ledger.spend(1)
        rows.append(_hit(row))
    cache.store(key, rows)
    return [dict(row) for row in rows]
