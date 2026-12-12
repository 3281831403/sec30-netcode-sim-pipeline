"""End to end wiring for one capture.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one question; ``summarize`` and ``text`` expose the
run summary.  A refused question never reaches assembly, so it cannot move a
counter or warm the store.
"""

from __future__ import annotations

from . import Ledger
from .cache import Cache
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 6


def build(lines, capacity=DEFAULT_CAPACITY, budget=None):
    """Build the state for a batch of raw lines.

    The intake ledger (an externally supplied ``budget`` when given, otherwise
    a throwaway) pays only for ingestion and board assembly.  The state carries
    a separate query ledger so question work is measured on its own.
    """
    intake_ledger = budget if budget is not None else Ledger()
    records, reasons, refusals, duplicates = ingest_mod.read(lines, intake_ledger)
    index_obj = index_mod.build(records, intake_ledger)
    seen = len(lines)
    accepted = len(records)
    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": Cache(capacity),
        "budget": Ledger(),
        "stats": {
            "seen": seen,
            "accepted": accepted,
            "rejected": seen - accepted,
            "reject_reasons": reasons,
            "requests": 0,
            "shown": 0,
        },
        "refusals": refusals,
        "rejected_lines": [entry["line"] for entry in refusals],
        "duplicates": duplicates,
    }


def search(state, spec):
    """Answer one question; ``{"ok": bool, "reason": str, "hits": [...]}``."""
    ok, reason = query_mod.check(spec)
    if not ok:
        # A refused question is no request at all: nothing moves.
        return {"ok": False, "reason": reason, "hits": []}
    hits = query_mod.run(state["index"], state["cache"], spec, state["budget"])
    state["stats"]["requests"] += 1
    state["stats"]["shown"] += len(hits)
    return {"ok": True, "reason": "", "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
