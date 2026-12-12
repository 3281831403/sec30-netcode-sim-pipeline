"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
worst players.  The document carries no clock or trace token, so the same batch
renders the identical text twice.  The text form is the same document with
sorted keys.
"""

from __future__ import annotations

import json

_VERSION = "9"


def build(state):
    """Collect the counters for one run as a fresh eleven-cell document."""
    index = state["index"]
    stats = state["stats"]
    cache = state["cache"].stats()
    worst = [row["pid"] for row in index["players"][:3]]
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": dict(stats["reject_reasons"]),
        "players": len(index["players"]),
        "frames": int(stats["accepted"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache["hits"]),
        "cache_misses": int(cache["misses"]),
        "top_pids": worst,
        "version": _VERSION,
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)
